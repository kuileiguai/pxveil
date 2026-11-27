/* 动作调试: play motions and expressions against a live model. */

import { $, api, el, pill, toast } from './core.js'
import { ACTION_LABELS, EXPRESSION_LABELS } from './labels.js'
import { modelById } from './lookups.js'
import { field, formValues, openModal, select } from './modal.js'
import { currentView, data } from './state.js'
let lab = { player: null, timer: 0, stageId: null, rows: new Map() }

function disposeLab() {
  clearInterval(lab.timer)
  lab.timer = 0
  try {
    lab.player?.destroy?.()
  } catch { /* the canvas may already be gone */ }
  lab.player = null
  lab.rows = new Map()
  lab.stageId = null
}

/**
 * Load the matching core once; the stage page does the same before importing.
 * Cubism 2 models use the legacy runtime, which reads `window.Live2D`.
 */

function ensureCubismCore(legacy = false) {
  const key = legacy ? 'Live2D' : 'Live2DCubismCore'
  const cacheKey = legacy ? 'live2d' : 'cubism'
  if (window[key]) return Promise.resolve()
  ensureCubismCore[cacheKey] ??= new Promise((resolve, reject) => {
    const script = document.createElement('script')
    script.src = `/assets/core/${legacy ? 'live2d.min.js' : 'live2dcubismcore.min.js'}`
    script.onload = resolve
    script.onerror = () => reject(new Error('Cubism Core 加载失败'))
    document.head.append(script)
  })
  return ensureCubismCore[cacheKey]
}

function renderMotionLab() {
  disposeLab()
  const host = $('view-motionlab')
  host.replaceChildren()

  const stageOptions = (data.stages || []).map((s) => [s.id, s.name || s.id])
  const stageSelect = select('lab-stage', stageOptions, lab.stageId || data.stages[0]?.id || 'default')
  const model = modelById((data.stages || []).find((s) => s.id === stageSelect.value)?.modelId)

  if (!model) {
    host.append(el('div', { class: 'empty', text: '这个舞台还没有绑定模型。先去「舞台」里绑定一个。' }))
    return
  }

  const canvas = el('canvas', { class: 'lab-canvas' })
  const stateLine = el('span', { class: 'lab-state', text: '加载中…' })
  const focusLine = el('span', { class: 'lab-state', text: 'focus 0.00 / 0.00' })
  const preview = el('div', { class: 'lab-preview' }, [
    canvas,
    el('div', { class: 'lab-overlay' }, [
      el('span', { class: 'pill', text: model.name }),
      el('span', { class: 'pill', text: model.format }),
    ]),
    el('div', { class: 'lab-readout' }, [stateLine, focusLine]),
  ])

  const tracking = el('input', { type: 'checkbox', name: 'tracking', checked: 'checked' })
  const trackingRow = el('label', { class: 'lab-toggle' }, [
    tracking,
    el('span', {}, [
      el('strong', { text: '眼神跟随鼠标' }),
      el('small', { text: '关闭后头部回到正中，便于确认动作本身有没有被注视方向带偏。' }),
    ]),
  ])

  const framing = select('lab-framing', [
    ['stage', '舞台构图'],
    ['contain', '完整显示'],
    ['cover', '铺满裁切'],
  ], 'stage')
  const zoom = el('input', {
    type: 'range', name: 'lab-zoom', min: '0.4', max: '2.4', step: '0.05',
    value: String(model.view?.zoom ?? 1),
  })
  const zoomValue = el('span', { class: 'lab-state', text: `${(model.view?.zoom ?? 1).toFixed(2)}×` })

  const actHost = el('div', { class: 'lab-list' })
  const exprHost = el('div', { class: 'lab-list' })
  const mapHost = el('div', {})
  const pad = el('div', { class: 'lab-pad' }, [
    el('button', { class: 'btn tiny', text: '左上', onclick: () => pinGaze(-0.8, 0.8) }),
    el('button', { class: 'btn tiny', text: '上', onclick: () => pinGaze(0, 0.9) }),
    el('button', { class: 'btn tiny', text: '右上', onclick: () => pinGaze(0.8, 0.8) }),
    el('button', { class: 'btn tiny', text: '左', onclick: () => pinGaze(-0.9, 0) }),
    el('button', { class: 'btn tiny', text: '正中', onclick: () => pinGaze(0, 0) }),
    el('button', { class: 'btn tiny', text: '右', onclick: () => pinGaze(0.9, 0) }),
    el('button', { class: 'btn tiny', text: '左下', onclick: () => pinGaze(-0.8, -0.8) }),
    el('button', { class: 'btn tiny', text: '下', onclick: () => pinGaze(0, -0.9) }),
    el('button', { class: 'btn tiny', text: '右下', onclick: () => pinGaze(0.8, -0.8) }),
  ])

  const grid = el('div', { class: 'lab-grid' }, [
    preview,
    el('div', { class: 'lab-side' }, [
      field('舞台', stageSelect, '用这个舞台绑定的模型做调试，和线上是同一条渲染路径。'),
      field('构图', framing, '舞台构图沿用线上设置；动作幅度大时切「完整显示」能看到全身。'),
      el('div', { class: 'lab-zoom' }, [
        el('span', { class: 'lab-zoom-label', text: '缩放' }),
        zoom,
        zoomValue,
      ]),
      trackingRow,
      el('h3', { class: 'section-title', text: '手动注视' }),
      pad,
      el('p', { class: 'hint', text: '手动注视会关闭鼠标跟随，避免两者互相覆盖。' }),
      el('h3', { class: 'section-title', text: '动作' }),
      actHost,
      el('h3', { class: 'section-title', text: '表情' }),
      exprHost,
      el('h3', { class: 'section-title', text: '业务词 → 模型 id' }),
      mapHost,
      el('div', { class: 'card-actions' }, [
        el('button', { class: 'btn', text: '回到默认待机', onclick: () => lab.player?.restoreIdle?.() }),
        el('button', { class: 'btn ghost', text: '重置表情', onclick: () => lab.player?.setExpression?.(null) }),
      ]),
    ]),
  ])
  host.append(grid)

  /* Manual gaze is a one-of-nine choice, so the pad has to say which one is
     pinned. aria-pressed keeps it in the same "chosen" language as the bench
     pickers; re-enabling tracking releases the pin, so the pad clears too. */
  for (const button of pad.querySelectorAll('button')) {
    button.setAttribute('aria-pressed', 'false')
    button.addEventListener('click', () => {
      for (const peer of pad.querySelectorAll('button')) {
        peer.setAttribute('aria-pressed', String(peer === button))
      }
    })
  }
  tracking.addEventListener('change', () => {
    if (!tracking.checked) return
    for (const button of pad.querySelectorAll('button')) {
      button.setAttribute('aria-pressed', 'false')
    }
  })

  /* ---- build the action / expression lists from the model itself ---- */
  const reverseActions = new Map()
  for (const [word, target] of Object.entries(model.mapping?.actions || {})) {
    if (target) reverseActions.set(String(target), word)
  }
  const reverseExpressions = new Map()
  for (const [word, target] of Object.entries(model.mapping?.expressions || {})) {
    if (target) reverseExpressions.set(String(target), word)
  }

  const motions = (model.motions || []).filter((item) => item.id)
  const playable = motions.filter((item) => !item.idle)
  if (!playable.length) {
    actHost.append(el('div', { class: 'empty', text: '这个模型没有可触发的动作组。' }))
  }
  for (const motion of motions) {
    const word = reverseActions.get(motion.id)
    const button = el('button', {
      class: `lab-row${motion.idle ? ' idle' : ''}`,
      onclick: () => {
        if (motion.idle) {
          lab.player?.restoreIdle?.()
          return
        }
        lab.player?.act?.(motion.id)
      },
    }, [
      el('span', { class: 'lab-row-name', text: motion.label || motion.id }),
      el('span', { class: 'lab-row-id', text: motion.id }),
      word
        ? pill(`${ACTION_LABELS[word] || word}`, 'ok')
        : pill(motion.idle ? '待机' : '未映射', motion.idle ? '' : 'warn'),
      motion.idle
        ? null
        : el('button', {
          class: 'lab-row-link',
          type: 'button',
          text: '设为…',
          title: '把这个动作关联到业务词',
          onclick: (event) => {
            event.stopPropagation()
            assignWord('actions', motion.id)
          },
        }),
    ])
    lab.rows.set(motion.id, button)
    actHost.append(button)
  }

  const expressions = model.expressions || []
  if (!expressions.length) {
    exprHost.append(el('div', { class: 'empty', text: '这个模型没有表情文件。' }))
  }
  for (const expression of expressions) {
    const word = reverseExpressions.get(expression.id)
    exprHost.append(el('button', {
      class: 'lab-row',
      onclick: () => lab.player?.setExpression?.(expression.id),
    }, [
      el('span', { class: 'lab-row-name', text: expression.label || expression.id }),
      el('span', { class: 'lab-row-id', text: expression.id }),
      word ? pill(EXPRESSION_LABELS[word] || word, 'ok') : pill('未映射', 'warn'),
      el('button', {
        class: 'lab-row-link',
        type: 'button',
        text: '设为…',
        title: '把这个表情关联到业务词',
        onclick: (event) => {
          event.stopPropagation()
          assignWord('expressions', expression.id)
        },
      }),
    ]))
  }
  exprHost.append(el('button', {
    class: 'lab-row',
    onclick: () => lab.player?.setExpression?.(null),
  }, [
    el('span', { class: 'lab-row-name', text: '回到默认表情' }),
    el('span', { class: 'lab-row-id', text: 'neutral' }),
  ]))

  /* ---- mapping audit: which business words point at something real ---- */
  const motionIds = new Set(motions.map((item) => item.id))
  const expressionIds = new Set(expressions.map((item) => item.id))
  const mapTable = el('table', { class: 'table' }, [
    el('thead', {}, [el('tr', {}, [
      el('th', { text: '类型' }), el('th', { text: '业务词' }), el('th', { text: '模型 id' }),
      el('th', { text: '状态' }), el('th', { text: '' }),
    ])]),
  ])
  const mapBody = el('tbody')
  for (const [word, target] of Object.entries(model.mapping?.actions || {})) {
    if (!target) continue
    const ok = motionIds.has(String(target))
    mapBody.append(el('tr', {}, [
      el('td', { text: '动作' }),
      el('td', { text: `${word} · ${ACTION_LABELS[word] || word}` }),
      el('td', { text: String(target) }),
      el('td', {}, [ok ? pill('可播放', 'ok') : pill('找不到', 'bad')]),
      el('td', {}, [
        el('button', { class: 'btn tiny', text: '试播', onclick: () => lab.player?.act?.(String(target)) }),
      ]),
    ]))
  }
  for (const [word, target] of Object.entries(model.mapping?.expressions || {})) {
    if (!target) continue
    const ok = expressionIds.has(String(target))
    mapBody.append(el('tr', {}, [
      el('td', { text: '表情' }),
      el('td', { text: `${word} · ${EXPRESSION_LABELS[word] || word}` }),
      el('td', { text: String(target) }),
      el('td', {}, [ok ? pill('可播放', 'ok') : pill('找不到', 'bad')]),
      el('td', {}, [
        el('button', { class: 'btn tiny', text: '试播', onclick: () => lab.player?.setExpression?.(String(target)) }),
      ]),
    ]))
  }
  mapTable.append(mapBody)
  if (!mapBody.childElementCount) {
    mapHost.append(el('div', { class: 'empty', text: '这个模型还没有配置业务词映射。' }))
  } else {
    mapHost.append(mapTable)
  }

  /* ---- controls ---- */
  function pinGaze(x, y) {
    tracking.checked = false
    lab.player?.setPointerTracking?.(false)
    lab.player?.lookAt?.(x, y)
  }

  /**
   * Point a business word at this model id without leaving the lab.
   *
   * Mapping lives on the model, not the stage, so this writes the same
   * `mapping` field the 模型库 editor does — one source of truth, and the
   * stage picks it up on its next config fetch.
   */
  function assignWord(kind, modelId) {
    const labels = kind === 'actions' ? ACTION_LABELS : EXPRESSION_LABELS
    const current = model.mapping?.[kind] || {}
    const body = el('div', {}, [
      el('p', { class: 'hint', text: `选择要把「${modelId}」绑定到哪个业务词。已占用的词会被覆盖。` }),
      field('业务词', select('lab-word', [['', '— 不绑定 —'], ...Object.entries(labels)], Object.keys(current).find((w) => current[w] === modelId) || '')),
    ])
    openModal(`绑定 ${modelId}`, body, async () => {
      const word = formValues(body)['lab-word']
      const next = {
        expressions: { ...(model.mapping?.expressions || {}) },
        actions: { ...(model.mapping?.actions || {}) },
      }
      for (const [key, value] of Object.entries(next[kind])) {
        if (value === modelId) delete next[kind][key]
      }
      if (word) next[kind][word] = modelId
      await api(`/admin/api/models/${model.id}`, { method: 'PATCH', body: JSON.stringify({ mapping: next }) })
      await refresh()
      toast(word ? `已绑定到 ${labels[word] || word}` : '已解除绑定')
    })
  }

  tracking.addEventListener('change', () => {
    const on = tracking.checked
    lab.player?.setPointerTracking?.(on)
    toast(on ? '眼神跟随已开启' : '眼神跟随已关闭')
  })

  const applyFraming = () => {
    const mode = framing.value
    if (mode === 'stage') {
      lab.player?.setView?.(model.view || {})
    } else {
      // Debug framing is centred and unscaled: the point is to see the whole
      // performance, not to match the broadcast crop.
      lab.player?.setView?.({ fit: mode, zoom: Number(zoom.value), offsetX: 0, offsetY: 0 })
    }
    zoomValue.textContent = `${Number(zoom.value).toFixed(2)}×`
  }
  framing.addEventListener('change', () => {
    // The stage framing carries its own zoom (Haru ships 1.25), which would
    // immediately crop the head in "完整显示". Start debug framing at 1:1.
    if (framing.value !== 'stage') {
      zoom.value = '1'
    } else {
      zoom.value = String(model.view?.zoom ?? 1)
    }
    applyFraming()
  })
  zoom.addEventListener('input', applyFraming)

  stageSelect.addEventListener('change', () => {
    lab.stageId = stageSelect.value
    renderMotionLab()
  })

  /* ---- boot the renderer ---- */
  const legacy = model.format === 'cubism2'
  if (model.format !== 'cubism' && !legacy) {
    stateLine.textContent = '仅支持 Cubism 模型'
    preview.append(el('div', { class: 'lab-empty' }, [
      el('strong', { text: '这个模型不是 Cubism 格式' }),
      el('span', { text: '动作调试窗口驱动 model3.json 和 Cubism 2 的 model.json。映射表仍然可以核对，但无法在这里试播。' }),
    ]))
    return
  }

  ensureCubismCore(legacy)
    .then(async () => {
      if (currentView !== 'motionlab') return
      const { CubismStage } = await import(
        legacy ? '/assets/cubism/cubism2.js' : '/assets/cubism/cubism.js'
      )
      if (!CubismStage.isSupported()) {
        stateLine.textContent = '这个浏览器没有 WebGL2'
        return
      }
      const player = new CubismStage(canvas)
      lab.player = player
      await player.load(model.url, { mapping: model.mapping, view: model.view })
      player.setPointerTracking(tracking.checked)
      applyFraming()
      lab.timer = setInterval(() => {
        if (!lab.player) return
        const state = lab.player.getState?.()
        if (!state) return
        const motion = state.motion
        stateLine.textContent = motion?.group
          ? `${motion.group} #${motion.index}${motion.group === state.idleGroup ? ' · 待机' : ''}`
          : '无动作'
        focusLine.textContent = `focus ${state.focus.x.toFixed(2)} / ${state.focus.y.toFixed(2)}`
        const current = motion?.group ? `${motion.group}#${motion.index}` : null
        for (const [id, row] of lab.rows) {
          row.classList.toggle('active', id === current)
          row.setAttribute('aria-pressed', String(id === current))
        }
      }, 200)
    })
    .catch((error) => {
      stateLine.textContent = `加载失败：${error.message}`
    })
}

export { disposeLab, ensureCubismCore, lab, renderMotionLab }
