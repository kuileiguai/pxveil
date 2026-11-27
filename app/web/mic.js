/**
 * Microphone capture for the stage.
 *
 * Two paths, one socket (`/ws/voice`):
 *
 *  - **常听 / 唤醒**: an AudioWorklet captures 16 kHz mono PCM continuously.
 *    Where the wake word runs depends on `wake`:
 *      * client-side (default when the WASM assets are built): the browser
 *        detects it and **uploads nothing while idle**. On a hit it sends a
 *        `wake` event and starts streaming, with a short pre-roll so the first
 *        syllable of the question is not lost.
 *      * server-side (fallback, and what 桌宠壳 / 终端采集端 use): frames stream
 *        continuously and the server runs the KWS.
 *    Either way the server owns VAD / ASR / barge-in, so the page never decides
 *    when a sentence ends.
 *  - **按住说话**: MediaRecorder collects one blob per press. Needs no local
 *    models on the server, and is the fallback when they are not installed.
 *
 * `echoCancellation` is not optional: her voice comes out of the same machine's
 * speakers, and without it the recogniser hears her instead of the user (A2).
 */

import { createLocalWake, localWakeSupported } from '/wake-local.js'

const FRAME_SAMPLES = 1024 // ~64 ms at 16 kHz
// Audio kept while idle so a wake hit can hand the server the tail of the
// phrase plus the start of the question ("你好小哈，现在几点").
const PREROLL_SAMPLES = 16000 * 0.5

export function createMic({ stageId, sampleRate = 16000, onEvent, onError, onLevel, onStatus }) {
  let socket = null
  let stream = null
  let context = null
  let node = null
  let source = null
  let recorder = null
  let chunks = []
  let pending = []
  let pendingSamples = 0
  let mode = 'idle' // idle | pcm | ptt
  let wantPcm = false
  let connecting = null
  // Client-side wake state. `local` non-null means the browser owns detection;
  // `streaming` gates upload so standby costs zero bandwidth.
  let local = null
  let wakeConfig = null
  let streaming = false
  let preroll = []
  let prerollSamples = 0

  const url = () => {
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
    return `${scheme}://${location.host}/ws/voice?stage=${encodeURIComponent(stageId)}`
  }

  const emit = (payload) => {
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(payload))
  }

  const openSocket = () => {
    if (socket?.readyState === WebSocket.OPEN) return Promise.resolve(socket)
    if (connecting) return connecting
    const ws = new WebSocket(url())
    ws.binaryType = 'arraybuffer'
    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        // Upload gating follows the server's state machine, so a conversation
        // timeout hands detection back to the browser without a round trip.
        if (data?.type === 'voice' && local) {
          if (data.state === 'standby' || data.state === 'off') endConversation()
          else if (data.state === 'listening' || data.state === 'capturing' || data.state === 'transcribing') streaming = true
        }
        onEvent?.(data)
      } catch { /* ignore malformed frames */ }
    }
    ws.onclose = () => {
      socket = null
      connecting = null
      if (wantPcm) stopPcm()
      onEvent?.({ type: 'voice', state: 'off', reason: 'socket' })
    }
    socket = ws
    onStatus?.('连接语音服务', url())
    connecting = new Promise((resolve, reject) => {
      ws.addEventListener('open', () => {
        connecting = null
        onStatus?.('语音服务已连接')
        resolve(ws)
      }, { once: true })
      ws.addEventListener('error', () => {
        connecting = null
        reject(new Error('语音连接失败'))
      }, { once: true })
    })
    return connecting
  }

  const getStream = async () => {
    if (stream?.active) return stream
    onStatus?.('申请麦克风权限')
    stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    })
    const track = stream.getAudioTracks()[0]
    const settings = track?.getSettings?.() || {}
    onStatus?.('麦克风就绪', `${track?.label || '默认设备'} · ${settings.sampleRate || '?'}Hz · 回声消除 ${settings.echoCancellation ? '开' : '关'}`)
    return stream
  }

  const flush = () => {
    if (!pendingSamples || socket?.readyState !== WebSocket.OPEN) return
    const merged = new Int16Array(pendingSamples)
    let offset = 0
    for (const frame of pending) {
      merged.set(frame, offset)
      offset += frame.length
    }
    pending = []
    pendingSamples = 0
    socket.send(merged.buffer)
  }

  const toInt16 = (input) => {
    const frame = new Int16Array(input.length)
    for (let i = 0; i < input.length; i += 1) {
      const value = Math.max(-1, Math.min(1, input[i]))
      frame[i] = value < 0 ? value * 0x8000 : value * 0x7fff
    }
    return frame
  }

  /** Idle: keep a short tail of audio so a wake hit can pre-roll the question. */
  const keepPreroll = (frame) => {
    preroll.push(frame)
    prerollSamples += frame.length
    while (prerollSamples - preroll[0].length >= PREROLL_SAMPLES) {
      prerollSamples -= preroll[0].length
      preroll.shift()
    }
  }

  /** A local hit: hand the server the wake event, then start uploading. */
  const beginConversation = (label) => {
    if (streaming) return
    streaming = true
    emit({ type: 'wake', text: label })
    // Send the retained tail first, in order, so the question is not clipped.
    for (const frame of preroll) {
      pending.push(frame)
      pendingSamples += frame.length
    }
    preroll = []
    prerollSamples = 0
    flush()
    onStatus?.('唤醒命中（本地）', label)
  }

  /** Back to idle detection: stop uploading, resume the local spotter. */
  const endConversation = () => {
    if (!streaming) return
    streaming = false
    pending = []
    pendingSamples = 0
    preroll = []
    prerollSamples = 0
    local?.reset().catch(() => {})
  }

  /** Continuous capture: wake word (local or server) + server-side VAD. */
  async function startPcm(wake = null) {
    if (mode === 'pcm') return true
    wantPcm = true
    wakeConfig = wake
    try {
      await openSocket()
      const media = await getStream()
      // Asking the context for 16 kHz makes the browser resample the device
      // rate for us, so the worklet can stay a plain frame forwarder.
      context = new AudioContext({ sampleRate })
      if (context.state === 'suspended') await context.resume()
      // Chromium honours the requested rate; Firefox and some Safari builds
      // silently give 48 kHz instead. Sending 48k frames would make the 16k
      // wake model hear gibberish, so refuse rather than fail mysteriously.
      if (Math.abs(context.sampleRate - sampleRate) > 1) {
        throw new Error(
          `浏览器给的是 ${context.sampleRate}Hz，唤醒模型需要 ${sampleRate}Hz（换 Chrome / Edge 试试）`,
        )
      }
      await context.audioWorklet.addModule('/pcm-worklet.js')

      // Prefer client-side wake: idle uploads nothing and the hit needs no
      // network round trip. Fall back to the server spotter if it cannot load.
      if (wake?.enabled && wake?.local && localWakeSupported()) {
        onStatus?.('加载本地唤醒引擎', '首次约 17MB，之后浏览器缓存')
        local = createLocalWake({
          expected: wake.expected,
          score: wake.score,
          threshold: wake.threshold,
          onHit: (label) => beginConversation(label),
          onReady: (labels) => onStatus?.('本地唤醒就绪', labels.join(' / ')),
          onError: (error) => {
            // Going deaf is worse than uploading: drop to server-side wake.
            onStatus?.('本地唤醒不可用，改用服务端', error.message)
            local?.dispose()
            local = null
            streaming = true
            emit({ type: 'mode', mode: 'pcm', wake: 'server' })
          },
        })
        try {
          await local.loading
        } catch {
          local = null
        }
      }
      streaming = !local

      source = context.createMediaStreamSource(media)
      node = new AudioWorkletNode(context, 'pcm-capture')
      node.port.onmessage = (event) => {
        const input = event.data
        let peak = 0
        for (let i = 0; i < input.length; i += 1) {
          const value = Math.abs(input[i])
          if (value > peak) peak = value
        }
        onLevel?.(Math.min(1, peak))
        if (streaming) {
          pending.push(toInt16(input))
          pendingSamples += input.length
          if (pendingSamples >= FRAME_SAMPLES) flush()
          return
        }
        // Idle with local wake: detect here, upload nothing.
        const frame = toInt16(input)
        keepPreroll(frame)
        local?.feed(input, context.sampleRate)
      }
      source.connect(node)
      // A worklet with no destination connection is not pulled by the graph in
      // some browsers; route it through a muted gain so it always runs.
      const sink = context.createGain()
      sink.gain.value = 0
      node.connect(sink)
      sink.connect(context.destination)
      mode = 'pcm'
      emit({ type: 'mode', mode: 'pcm', wake: local ? 'client' : 'server' })
      onStatus?.(
        '常听已开启',
        `${context.sampleRate}Hz 单声道 · 唤醒在${local ? '浏览器本地（待机不上传）' : '服务端'}`,
      )
      return true
    } catch (error) {
      wantPcm = false
      stopPcm()
      onError?.(error)
      return false
    }
  }

  function stopPcm() {
    const wasPcm = mode === 'pcm'
    wantPcm = false
    pending = []
    pendingSamples = 0
    preroll = []
    prerollSamples = 0
    streaming = false
    local?.dispose()
    local = null
    if (wasPcm) emit({ type: 'close' })
    try { node?.port.close() } catch { /* already closed */ }
    node?.disconnect()
    source?.disconnect()
    node = null
    source = null
    if (context) {
      context.close().catch(() => {})
      context = null
    }
    // Push-to-talk owns its own stream; only release the shared one here.
    if (wasPcm && !recorder) releaseStream()
    if (wasPcm) mode = 'idle'
    if (wasPcm) onStatus?.('常听已关闭')
  }

  const releaseStream = () => {
    stream?.getTracks().forEach((track) => track.stop())
    stream = null
  }

  /** Push-to-talk: one MediaRecorder blob per press. */
  async function startPtt() {
    if (recorder) return true
    // Continuous capture and MediaRecorder cannot share the graph cleanly;
    // suspend the worklet path for the duration of the press.
    const wasPcm = mode === 'pcm'
    if (wasPcm) {
      node?.disconnect()
      source?.disconnect()
    }
    try {
      await openSocket()
      const media = await getStream()
      const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : ''
      recorder = new MediaRecorder(media, mime ? { mimeType: mime } : undefined)
      chunks = []
      recorder.ondataavailable = (event) => {
        if (event.data?.size) chunks.push(event.data)
      }
      recorder.onstop = () => {
        const blob = new Blob(chunks, { type: recorder?.mimeType || 'audio/webm' })
        chunks = []
        recorder = null
        if (!wasPcm) releaseStream()
        if (wasPcm) {
          // Reconnect the continuous graph so wake word resumes after the press.
          try {
            source = context.createMediaStreamSource(stream)
            source.connect(node)
          } catch { /* context was closed */ }
        }
        if (!blob.size) {
          emit({ type: 'cancel' })
          return
        }
        blob.arrayBuffer().then((buffer) => {
          emit({ type: 'start', mime: blob.type })
          if (socket?.readyState === WebSocket.OPEN) socket.send(buffer)
          emit({ type: 'commit' })
        })
      }
      emit({ type: 'start', mime: recorder.mimeType })
      recorder.start()
      mode = wasPcm ? 'pcm+ptt' : 'ptt'
      return true
    } catch (error) {
      recorder = null
      onError?.(error)
      return false
    }
  }

  function stopPtt() {
    if (recorder && recorder.state !== 'inactive') recorder.stop()
  }

  function dispose() {
    stopPtt()
    stopPcm()
    releaseStream()
    try { socket?.close() } catch { /* already closed */ }
    socket = null
  }

  return {
    startPcm,
    stopPcm,
    startPtt,
    stopPtt,
    dispose,
    bargeIn: () => emit({ type: 'barge_in' }),
    get active() { return mode !== 'idle' },
    get listening() { return wantPcm },
    get pttActive() { return Boolean(recorder) },
    get mode() { return mode },
    /** True when the browser owns wake detection (idle uploads nothing). */
    get localWake() { return Boolean(local) },
    /** Audio blocks the local detector never got to. Non-zero = lost sensitivity. */
    get wakeDropped() { return local?.dropped || 0 },
    /** Blocks still waiting on the detector worker (0-2). */
    get wakeBacklog() { return local?.backlog || 0 },
    /** Mean decode time for a 100 ms block; over 100 means the machine is behind. */
    get wakeDecodeMs() { return local?.decodeMs || 0 },
    /** Blocks offered to the detector, decoded or dropped. */
    get wakeBlocks() { return local?.blocks || 0 },
    /** True while audio is actually being uploaded. */
    get uploading() { return streaming && mode === 'pcm' },
  }
}

export const micSupported = () =>
  Boolean(navigator.mediaDevices?.getUserMedia) &&
  typeof AudioWorkletNode !== 'undefined' &&
  typeof MediaRecorder !== 'undefined'