/* 训练数据: synthesize wake-word corpora, augment, verify, package. */

import { $, api, el, pill, toast } from './core.js'
import { statTile } from './knowledge.js'
import { field, input } from './modal.js'
let datasetCache = null

let datasetJobPoll = null

let datasetJobId = null

async function renderDataset() {
  const host = $('view-dataset')
  if (!host) return
  if (datasetJobPoll) {
    clearInterval(datasetJobPoll)
    datasetJobPoll = null
  }
  host.replaceChildren(el('div', { class: 'empty', text: '加载中…' }))
  try {
    datasetCache = await api('/admin/api/dataset')
  } catch (error) {
    host.replaceChildren(el('div', { class: 'empty', text: `加载失败：${error.message}` }))
    return
  }
  drawDataset(host)
}

function drawDataset(host) {
  const cfg = datasetCache.config
  const voices = datasetCache.voices || []
  const estimate = datasetCache.estimate || {}
  const ffmpeg = datasetCache.ffmpeg !== false

  const wakeWords = [...(cfg.wakeWords || [])]
  const nearMiss = [...((cfg.negatives || {}).nearMiss || [])]

  const wordsHost = el('div', { class: 'ds-chips' })
  const drawWords = () => {
    wordsHost.replaceChildren()
    if (!wakeWords.length) {
      wordsHost.append(el('span', { class: 'hint', text: '还没有唤醒词。先加一个，例如「你好小哈」。' }))
      return
    }
    wakeWords.forEach((word, index) => {
      const chip = el('span', { class: 'ds-chip' }, [
        el('span', { text: word }),
        el('button', {
          class: 'ds-chip-x',
          type: 'button',
          text: '×',
          title: '移除',
          'aria-label': `移除 ${word}`,
          onclick: () => {
            wakeWords.splice(index, 1)
            drawWords()
          },
        }),
      ])
      wordsHost.append(chip)
    })
  }
  drawWords()

  const wordInput = input('ds-word', '', { placeholder: '输入唤醒词，回车添加' })
  wordInput.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter') return
    event.preventDefault()
    const value = wordInput.value.trim()
    if (!value || wakeWords.includes(value)) return
    wakeWords.push(value)
    wordInput.value = ''
    drawWords()
  })

  const nearHost = el('div', { class: 'ds-chips' })
  const drawNear = () => {
    nearHost.replaceChildren()
    if (!nearMiss.length) {
      nearHost.append(el('span', { class: 'hint', text: '还没有近似词。点「生成近似词」按拼音自动造一批。' }))
      return
    }
    nearMiss.forEach((word, index) => {
      nearHost.append(
        el('span', { class: 'ds-chip subtle' }, [
          el('span', { text: word }),
          el('button', {
            class: 'ds-chip-x',
            type: 'button',
            text: '×',
            title: '移除',
            'aria-label': `移除 ${word}`,
            onclick: () => {
              nearMiss.splice(index, 1)
              drawNear()
            },
          }),
        ]),
      )
    })
  }
  drawNear()

  const nearStatus = el('span', { class: 'hint' })
  const genNear = el('button', {
    class: 'btn tiny',
    text: '生成近似词',
    onclick: async () => {
      const word = wakeWords[0]
      if (!word) {
        toast('先加一个唤醒词')
        return
      }
      nearStatus.textContent = '生成中…'
      try {
        const result = await api('/admin/api/dataset/near-miss', {
          method: 'POST',
          body: JSON.stringify({ wakeWords: [word], count: 16 }),
        })
        for (const item of result.words || []) {
          if (!nearMiss.includes(item)) nearMiss.push(item)
        }
        drawNear()
        nearStatus.textContent = result.source === 'llm' ? '已用大模型生成' : '已按拼音生成'
      } catch (error) {
        nearStatus.textContent = error.message
      }
    },
  })

  const selectedVoices = new Set(
    Object.entries(cfg.voices?.selected || {}).flatMap(([pid, list]) =>
      (list || []).map((voice) => `${pid}|${voice}`),
    ),
  )
  const voiceList = el('div', { class: 'ds-voices' })
  const drawVoices = () => {
    voiceList.replaceChildren()
    if (!voices.length) {
      voiceList.append(
        el('div', {
          class: 'empty',
          text: '没有可用音色。先去「接入 → 供应商」配一个语音合成，再回来。',
        }),
      )
      return
    }
    const byProvider = new Map()
    for (const voice of voices) {
      const list = byProvider.get(voice.providerName) || []
      list.push(voice)
      byProvider.set(voice.providerName, list)
    }
    for (const [providerName, list] of byProvider) {
      const group = el('div', { class: 'ds-voice-group' }, [
        el('div', { class: 'ds-voice-head' }, [
          el('strong', { text: providerName }),
          pill(`${list.length} 个音色`, ''),
        ]),
      ])
      const chips = el('div', { class: 'ds-chips' })
      for (const voice of list) {
        const key = `${voice.providerId}|${voice.voice}`
        const on = !selectedVoices.size || selectedVoices.has(key)
        const chip = el('button', {
          class: `ds-chip toggle${on ? ' on' : ''}`,
          text: voice.name || voice.voice,
          title: voice.voice,
          'aria-pressed': String(Boolean(on)),
          onclick: () => {
            if (selectedVoices.has(key)) selectedVoices.delete(key)
            else selectedVoices.add(key)
            chip.classList.toggle('on')
            chip.setAttribute('aria-pressed', String(chip.classList.contains('on')))
          },
        })
        chips.append(chip)
      }
      group.append(chips)
      voiceList.append(group)
    }
  }
  drawVoices()

  const perVoice = input('ds-per-voice', String(cfg.voices?.perVoice ?? 8), {
    type: 'number',
    min: '1',
    max: '60',
  })
  const negRatio = input('ds-neg-ratio', String(cfg.negatives?.ratio ?? 3), {
    type: 'number',
    min: '0',
    max: '20',
  })
  const speedMin = input('ds-speed-min', String(cfg.variation?.speed?.[0] ?? 0.85), {
    type: 'number',
    step: '0.05',
  })
  const speedMax = input('ds-speed-max', String(cfg.variation?.speed?.[1] ?? 1.15), {
    type: 'number',
    step: '0.05',
  })
  const pitchRange = input('ds-pitch', String(cfg.variation?.pitch?.[1] ?? 3), { type: 'number', step: '1' })
  const volRange = input('ds-volume', String(cfg.variation?.volume?.[1] ?? 4), { type: 'number', step: '1' })
  const maxClips = input('ds-max', String(cfg.limits?.maxClips ?? 4000), { type: 'number', min: '1' })

  const asrCheck = el('input', {
    type: 'checkbox',
    name: 'ds-asr',
    checked: cfg.quality?.asrCheck === false ? null : 'checked',
  })
  const augRir = el('input', { type: 'checkbox', name: 'ds-rir', checked: cfg.augment?.rir === false ? null : 'checked' })
  const augNoise = el('input', {
    type: 'checkbox',
    name: 'ds-noise',
    checked: cfg.augment?.noise === false ? null : 'checked',
  })
  const augCodec = el('input', {
    type: 'checkbox',
    name: 'ds-codec',
    checked: cfg.augment?.codec === false ? null : 'checked',
  })

  const buildConfig = () => ({
    wakeWords,
    negatives: { enabled: true, nearMiss, ratio: Number(negRatio.value) || 0 },
    voices: {
      perVoice: Number(perVoice.value) || 8,
      selected: selectedVoices.size
        ? [...selectedVoices].reduce((acc, key) => {
            const [pid, voice] = key.split('|')
            ;(acc[pid] ||= []).push(voice)
            return acc
          }, {})
        : {},
    },
    variation: {
      speed: [Number(speedMin.value) || 0.85, Number(speedMax.value) || 1.15],
      pitch: [-Math.abs(Number(pitchRange.value) || 3), Math.abs(Number(pitchRange.value) || 3)],
      volume: [-Math.abs(Number(volRange.value) || 4), Math.abs(Number(volRange.value) || 4)],
    },
    augment: { enabled: true, rir: augRir.checked, noise: augNoise.checked, codec: augCodec.checked },
    quality: { asrCheck: asrCheck.checked },
    limits: { maxClips: Number(maxClips.value) || 4000 },
  })

  const stats = el('div', { class: 'stat-row' }, [
    statTile('预计条数', estimate.clips ?? '—'),
    statTile('正样本', estimate.positive ?? '—'),
    statTile('负样本', estimate.negative ?? '—'),
    statTile('音色数', estimate.voices ?? '—'),
  ])

  const planBtn = el('button', {
    class: 'btn tiny',
    text: '重新估算',
    onclick: async () => {
      try {
        const result = await api('/admin/api/dataset/plan', {
          method: 'POST',
          body: JSON.stringify({ config: buildConfig() }),
        })
        const next = result.estimate || {}
        stats.replaceChildren(
          statTile('预计条数', next.clips ?? 0),
          statTile('正样本', next.positive ?? 0),
          statTile('负样本', next.negative ?? 0),
          statTile('音色数', next.voices ?? 0),
        )
        toast(`${next.clips} 条 / ${next.characters} 字`)
      } catch (error) {
        toast(error.message)
      }
    },
  })

  const saveBtn = el('button', {
    class: 'btn tiny',
    text: '保存配置',
    onclick: async () => {
      try {
        await api('/admin/api/dataset', { method: 'PATCH', body: JSON.stringify({ config: buildConfig() }) })
        toast('已保存')
      } catch (error) {
        toast(error.message)
      }
    },
  })

  const startBtn = el('button', {
    class: 'btn primary',
    text: '开始生成',
    onclick: async () => {
      if (!wakeWords.length) {
        toast('先加一个唤醒词')
        return
      }
      startBtn.disabled = true
      try {
        const result = await api('/admin/api/dataset/generate', {
          method: 'POST',
          body: JSON.stringify({ config: buildConfig() }),
        })
        datasetJobId = result.job.id
        toast(`已开始：${result.estimate.clips} 条`)
        pollDatasetJob(host)
      } catch (error) {
        toast(error.message)
      } finally {
        startBtn.disabled = false
      }
    },
  })

  const warn = ffmpeg
    ? null
    : el('div', { class: 'ds-warn' }, [
        el('strong', { text: '缺少 ffmpeg' }),
        el('span', { text: ' 生成需要 ffmpeg 做转码和增强，装好并加进 PATH 再回来。' }),
      ])

  const parts = [
    el('div', { class: 'ds-head' }, [
      el('div', {}, [
        el('h3', { class: 'section-title', text: '唤醒词' }),
        el('p', { class: 'hint', text: '每个词会在每个音色下生成多条，参数各不相同。' }),
        wordsHost,
        el('div', { class: 'ds-add' }, [wordInput]),
      ]),
    ]),
    el('div', { class: 'ds-section' }, [
      el('div', { class: 'ds-section-head' }, [
        el('h3', { class: 'section-title', text: '近似词（负样本）' }),
        el('div', { class: 'card-actions' }, [nearStatus, genNear]),
      ]),
      el('p', {
        class: 'hint',
        text: '误唤醒比漏唤醒更糟。这些词会被合成成「不该唤醒」的负样本。',
      }),
      nearHost,
    ]),
    el('div', { class: 'ds-section' }, [
      el('div', { class: 'ds-section-head' }, [
        el('h3', { class: 'section-title', text: '音色' }),
        pill(`${voices.length} 个可用`, voices.length ? 'ok' : 'bad'),
      ]),
      el('p', { class: 'hint', text: '全不选表示用全部音色。音色多样性比条数更重要。' }),
      voiceList,
    ]),
    el('div', { class: 'ds-section' }, [
      el('h3', { class: 'section-title', text: '规模与变化' }),
      el('div', { class: 'ds-grid' }, [
        field('每个音色条数', perVoice, '同一音色重复多少次，每次语速/音高/音量都不同。'),
        field('负样本倍率', negRatio, '相对正样本的近似词数量。'),
        field('语速下限', speedMin),
        field('语速上限', speedMax),
        field('音高幅度（半音）', pitchRange),
        field('音量幅度（dB）', volRange),
        field('最多条数', maxClips, '防止误配一个巨大的数字。'),
      ]),
    ]),
    el('div', { class: 'ds-section' }, [
      el('h3', { class: 'section-title', text: '增强与质检' }),
      el('div', { class: 'ds-toggles' }, [
        el('label', { class: 'check' }, [asrCheck, el('span', { text: 'ASR 回转校验（推荐）' })]),
        el('label', { class: 'check' }, [augRir, el('span', { text: '房间混响' })]),
        el('label', { class: 'check' }, [augNoise, el('span', { text: '背景噪声 + 频响' })]),
        el('label', { class: 'check' }, [augCodec, el('span', { text: 'Opus 编解码往返' })]),
      ]),
      el('p', {
        class: 'hint',
        text: 'TTS 太干净会过拟合。这几项把「录音棚」拉回「真实麦克风」。',
      }),
    ]),
    stats,
    el('div', { class: 'ds-actions' }, [planBtn, saveBtn, startBtn]),
    el('div', { id: 'ds-job' }),
  ]
  // `replaceChildren` would stringify a null into "null" on the page; only
  // the missing-ffmpeg banner is conditional.
  if (warn) parts.unshift(warn)
  host.replaceChildren(...parts)

  if (datasetJobId) pollDatasetJob(host)
}

function pollDatasetJob(host) {
  if (datasetJobPoll) clearInterval(datasetJobPoll)
  const draw = async () => {
    if (!datasetJobId) return
    let payload
    try {
      payload = await api(`/admin/api/dataset/jobs/${encodeURIComponent(datasetJobId)}`)
    } catch {
      return
    }
    const slot = $('ds-job')
    if (!slot) return
    const job = payload.job
    const done = ['done', 'cancelled', 'error'].includes(job.stage)
    const jobParts = [
        el('div', { class: 'ds-job-head' }, [
          el('strong', { text: `任务 ${job.id}` }),
          pill(job.stage, done ? (job.stage === 'done' ? 'ok' : 'warn') : ''),
        ]),
        el('div', { class: 'ds-bar' }, [
          el('div', { class: 'ds-bar-fill', style: `width:${job.percent}%` }),
        ]),
        el('div', { class: 'ds-job-meta' }, [
          el('span', { text: `${job.done}/${job.total}（成功 ${job.ok}，失败 ${job.failed}）` }),
          el('span', { text: job.etaSeconds ? `约剩 ${job.etaSeconds}s` : job.message || '' }),
        ]),
    ]
    if (job.failures?.length) {
      jobParts.push(
        el('div', { class: 'ds-failures' }, job.failures.map((item) =>
          el('div', { class: 'ds-failure', text: `${item.text}：${item.reason}` }),
        )),
      )
    }
    const actions = []
    if (!done) {
      actions.push(
        el('button', {
          class: 'btn tiny danger',
          text: '取消',
          onclick: async () => {
            await api(`/admin/api/dataset/jobs/${job.id}/cancel`, { method: 'POST' })
            toast('已请求取消')
          },
        }),
      )
    }
    if (job.archive) {
      actions.push(
        el('a', {
          class: 'btn tiny primary',
          href: `/admin/api/dataset/jobs/${job.id}/download`,
          text: `下载 ${job.archive}`,
        }),
      )
    }
    if (actions.length) jobParts.push(el('div', { class: 'ds-job-actions' }, actions))
    slot.replaceChildren(el('div', { class: 'ds-job' }, jobParts))
    if (done && datasetJobPoll) {
      clearInterval(datasetJobPoll)
      datasetJobPoll = null
    }
  }
  draw()
  datasetJobPoll = window.setInterval(draw, 1500)
}

export { datasetCache, datasetJobId, datasetJobPoll, drawDataset, pollDatasetJob, renderDataset }
