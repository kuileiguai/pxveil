/**
 * 客户端唤醒检测（A0）。
 *
 * 唤醒判定放在浏览器里跑，而不是把常听音频一直往服务端推：
 *
 *   - 待机期间**一个字节都不上传**。之前常听是 ~32KB/s 持续推流，现在只有
 *     真的唤醒了才开始送音频，隐私和带宽都好得多。
 *   - 命中不用等网络往返，喊完立刻响应。
 *   - 服务端 CPU 不再为每个挂机页面跑 KWS 推理。
 *
 * 引擎是 sherpa-onnx 的 WASM 构建，跑在独立 Worker 里，不阻塞 UI 和渲染。
 * 模型和服务端用的是**同一份** int8 权重（tools/pack_wake_wasm.py 从本地
 * ONNX 打包），所以两边判定一致，不会出现「网页能唤醒、桌宠不能」这种分裂。
 *
 * 关键词用结构化 API 传（tokens + score + threshold），不经过关键词文本文件，
 * 因此踩不到 `:score` / `#threshold` 分隔符那类坑。
 *
 * 桌宠壳 / 终端麦克风阵列跑不了浏览器 WASM，它们继续用服务端的 Python KWS
 * （server/wake.py），协议一致：都是发一个 wake 事件给舞台。
 */

const BASE = '/assets/wake'

// Feed the detector in 100 ms blocks, not one AudioWorklet quantum at a time.
// The worklet posts 128-sample (8 ms) frames; calling processAudio that often
// means ~125 Worker round-trips and ONNX runs per second, and the ones that
// arrive while the worker is still busy get thrown away. The audio that
// reaches the model then has holes in it, which halves recall without any
// visible error. 1600 samples is the granularity the reference
// (F:\web端唤醒词测试) uses, and it is what made the two feel different.
const CHUNK_SAMPLES = 1600
// In-flight + this many blocks = up to 500 ms of tolerance before dropping.
// Plenty for a busy machine; a sustained overrun still drains, not grows.
const MAX_QUEUE = 4

/** Lazy: the engine is ~12MB and the model ~5MB. Never load them on page open. */
let enginePromise = null

function loadEngine() {
  if (!enginePromise) {
    enginePromise = (async () => {
      const [data, metadata] = await Promise.all([
        fetch(`${BASE}/preload.data`),
        fetch(`${BASE}/preload.js.metadata`),
      ])
      if (!data.ok || !metadata.ok) {
        throw new Error('唤醒模型下载失败：先跑 tools/pack_wake_wasm.py')
      }
      return { data: await data.arrayBuffer(), metadata: await metadata.json() }
    })().catch((error) => {
      enginePromise = null
      throw error
    })
  }
  return enginePromise
}

/** True when this browser can run the detector at all. */
export function localWakeSupported() {
  return typeof WebAssembly === 'object' && typeof Worker !== 'undefined' && typeof AudioWorkletNode !== 'undefined'
}

/**
 * Build keyword entries from the server's pinyin tokens.
 * `expected` comes from /api/config: [{word, tokens}].
 */
export function keywordEntries(expected, { score = 1.5, threshold = 0.25 } = {}) {
  return (expected || [])
    .filter((item) => item?.word && Array.isArray(item.tokens) && item.tokens.length)
    .map((item) => ({
      label: item.word,
      score,
      threshold,
      matches: [{ tokens: item.tokens }],
    }))
}

/**
 * One local wake detector.
 *
 * `onHit(label, tokens)` fires per detection. `onError` reports a fatal problem
 * so the caller can fall back to server-side wake rather than going deaf.
 */
export function createLocalWake({ expected, score = 1.5, threshold = 0.25, onHit, onError, onReady }) {
  let spotter = null
  let worker = null
  let disposed = false
  let busy = false
  let dropped = 0
  let ready = false
  // Accumulation for CHUNK_SAMPLES-sized blocks, and the blocks waiting while
  // the worker is busy (bounded, so latency cannot grow without limit).
  let pending = new Float32Array(CHUNK_SAMPLES)
  let pendingLen = 0
  let queued = []
  let rate = 16000
  // Inference cost, for the "is this machine keeping up" question. One 100 ms
  // block must decode in under 100 ms or audio starts being dropped.
  let inferMs = 0
  let inferCount = 0

  const start = async () => {
    const entries = keywordEntries(expected, { score, threshold })
    if (!entries.length) throw new Error('没有可用的唤醒词读音')
    const model = await loadEngine()
    if (disposed) return null
    // The package's default entry imports bare specifiers; use the bundled
    // worker and the thin client that talks to it.
    const { createKeywordSpotter } = await import(`${BASE}/kws-client.js`)
    worker = new Worker(`${BASE}/kws-worker.js`, { type: 'module' })
    spotter = await createKeywordSpotter({ model, keywords: entries }, { worker })
    if (disposed) {
      spotter.dispose()
      spotter = null
      return null
    }
    ready = true
    onReady?.(entries.map((entry) => entry.label))
    return spotter
  }

  const run = (block) => {
    busy = true
    const started = performance.now()
    spotter
      .processAudio(block, rate)
      .then((hits) => {
        for (const hit of hits || []) onHit?.(hit.label, hit.tokens)
      })
      .catch((error) => onError?.(error))
      .finally(() => {
        busy = false
        inferMs += performance.now() - started
        inferCount += 1
        const next = queued.shift()
        if (next) run(next)
      })
  }

  /** Queue one full block; drop only when the worker is far behind. */
  const submit = (block) => {
    if (!busy) {
      run(block)
    } else if (queued.length < MAX_QUEUE) {
      queued.push(block)
    } else {
      dropped += 1
    }
  }

  const promise = start().catch((error) => {
    ready = false
    onError?.(error)
    throw error
  })

  return {
    get ready() {
      return ready
    },
    /** 100 ms blocks the worker never got to. Should stay 0; grows on a weak PC. */
    get dropped() {
      return dropped
    },
    /** Blocks waiting for the worker right now (0-2). */
    get backlog() {
      return queued.length
    },
    /** Mean decode time per 100 ms block. Must stay under 100 ms. */
    get decodeMs() {
      return inferCount ? inferMs / inferCount : 0
    },
    /** Blocks offered to the detector, decoded or not. */
    get blocks() {
      return inferCount + dropped
    },
    loading: promise,
    /** Feed mono float PCM. Never awaits: audio must not stall the worklet. */
    feed(samples, sampleRate) {
      if (!ready || disposed || !spotter) return
      rate = sampleRate || rate
      // Clamp as we copy: capture can hand back samples a hair outside
      // [-1, 1] (device gain, fake devices) and the detector rejects a whole
      // block when that happens.
      for (let i = 0; i < samples.length; i += 1) {
        const value = samples[i]
        pending[pendingLen] = value > 1 ? 1 : value < -1 ? -1 : value || 0
        pendingLen += 1
        if (pendingLen === CHUNK_SAMPLES) {
          submit(pending)
          pending = new Float32Array(CHUNK_SAMPLES)
          pendingLen = 0
        }
      }
    },
    /** Hot-swap keywords/threshold without reloading the model. */
    async update(nextExpected, next = {}) {
      if (!spotter || disposed) return
      const entries = keywordEntries(nextExpected ?? expected, {
        score: next.score ?? score,
        threshold: next.threshold ?? threshold,
      })
      await spotter.setKeywords(entries)
    },
    async reset() {
      pendingLen = 0
      queued = []
      if (spotter && !disposed) await spotter.reset()
    },
    dispose() {
      disposed = true
      ready = false
      try {
        spotter?.dispose()
      } catch {
        /* already gone */
      }
      spotter = null
      worker = null
    },
  }
}