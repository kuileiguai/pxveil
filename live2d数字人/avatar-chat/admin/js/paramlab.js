/* 参数调试: drag Cubism parameters and save reusable snapshots. */

import { $, el, toast } from './core.js'
import { modelById } from './lookups.js'
import { field, select } from './modal.js'
import { ensureCubismCore } from './motionlab.js'
import { currentView, data } from './state.js'
let params = { player: null, timer: 0, stageId: null, modelId: null, pins: new Map(), rows: new Map() }

function disposeParams() {
  clearInterval(params.timer)
  params.timer = 0
  try {
    params.player?.destroy?.()
  } catch { /* the canvas may already be gone */ }
  params.player = null
  params.pins = new Map()
  params.rows = new Map()
  params.stageId = null
  params.modelId = null
}

/**
 * The parameter table the panel shows.
 *
 * Ranges must come from the live core model (the moc3 owns them); cdi3 only
 * supplies names and groups. A model without cdi3 still works, it just shows
 * ids, and parameters missing from cdi3 are appended so nothing is hidden.
 */

function parameterRows(model, live) {
  const display = model.display || {}
  const meta = new Map((display.parameters || []).map((item) => [item.id, item]))
  const groups = new Map((display.groups || []).map((item) => [item.id, item]))
  const rows = []
  const seen = new Set()
  for (const entry of live) {
    const info = meta.get(entry.id)
    const groupId = info?.group || ''
    const group = groups.get(groupId)
    rows.push({
      ...entry,
      name: info?.name || entry.id,
      groupId,
      groupName: group?.name || (groupId ? groupId : '其他'),
    })
    seen.add(entry.id)
  }
  for (const info of display.parameters || []) {
    if (seen.has(info.id)) continue
    const group = groups.get(info.group || '')
    rows.push({
      id: info.id,
      index: -1,
      min: 0,
      max: 1,
      default: 0,
      name: info.name || info.id,
      groupId: info.group || '',
      groupName: group?.name || (info.group ? info.group : '其他'),
    })
  }
  return rows
}

/**
 * A step that lands on the values an operator actually types.
 *
 * A fixed `span / 200` looks fine but produces grids like 0.3, so a natural
 * value (25° for ParamAngleX) is off-grid and browsers snap it away.
 */

function paramStep(min, max) {
  const span = Math.abs(max - min)
  if (span <= 2) return 0.01
  if (span <= 10) return 0.05
  if (span <= 60) return 0.5
  return 1
}

function renderParams() {
  disposeParams()
  const host = $('view-params')
  host.replaceChildren()

  const stageOptions = (data.stages || []).map((s) => [s.id, s.name || s.id])
  const stageSelect = select('param-stage', stageOptions, params.stageId || data.stages[0]?.id || 'default')
  const stage = (data.stages || []).find((s) => s.id === stageSelect.value)
  const model = modelById(stage?.modelId)

  if (!model) {
    host.append(el('div', { class: 'empty', text: '这个舞台还没有绑定模型。先去「舞台」里绑定一个。' }))
    return
  }
  if (model.format !== 'cubism' && model.format !== 'cubism2') {
    host.append(el('div', { class: 'empty', text: '参数调试只支持 Cubism 模型。LivLiv 模型没有 Cubism 参数表。' }))
    return
  }

  const canvas = el('canvas', { class: 'lab-canvas' })
  const stateLine = el('span', { class: 'lab-state', text: '加载中…' })
  const pinLine = el('span', { class: 'lab-state', text: '锁定 0' })
  const preview = el('div', { class: 'lab-preview' }, [
    canvas,
    el('div', { class: 'lab-overlay' }, [
      el('span', { class: 'pill', text: model.name }),
      el('span', { class: 'pill', text: model.display ? 'cdi3' : '无 cdi3' }),
    ]),
    el('div', { class: 'lab-readout' }, [stateLine, pinLine]),
  ])

  const search = el('input', { type: 'search', name: 'param-search', placeholder: '搜参数名或 id，例如 Angle / 目 / 口' })
  const onlyPinned = el('input', { type: 'checkbox', name: 'param-only-pinned' })
  const tracking = el('input', { type: 'checkbox', name: 'param-tracking', checked: 'checked' })

  const paramHost = el('div', { class: 'param-groups' })
  const partHost = el('div', { class: 'lab-list' })
  const side = el('div', { class: 'lab-side' }, [
    field('舞台', stageSelect, '参数调试读取的是这个舞台绑定的模型，和线上同一条渲染路径。'),
    el('label', { class: 'lab-toggle' }, [
      tracking,
      el('span', {}, [
        el('strong', { text: '眼神跟随鼠标' }),
        el('small', { text: '调头部角度时建议关掉，否则鼠标位置会叠加到 ParamAngleX/Y 上。' }),
      ]),
    ]),
    el('div', { class: 'param-toolbar' }, [
      search,
      el('label', { class: 'param-filter' }, [onlyPinned, el('span', { text: '只看已锁定' })]),
    ]),
    el('h3', { class: 'section-title', text: '参数' }),
    paramHost,
    el('h3', { class: 'section-title', text: '部件透明度' }),
    partHost,
    el('div', { class: 'card-actions' }, [
      el('button', { class: 'btn', text: '解除全部锁定', onclick: resetPins }),
      el('button', { class: 'btn ghost', text: '复制当前参数 JSON', onclick: copySnapshot }),
    ]),
  ])

  host.append(el('div', { class: 'lab-grid' }, [preview, side]))

  /* ---- slider rows, built once the core model is loaded ---- */
  function buildRows() {
    const player = params.player
    if (!player) return
    params.rows = new Map()
    const live = player.getParameters?.() || []
    const rows = parameterRows(model, live)
    paramHost.replaceChildren()
    const byGroup = new Map()
    for (const row of rows) {
      if (!byGroup.has(row.groupId)) {
        byGroup.set(row.groupId, { name: row.groupName, rows: [] })
      }
      byGroup.get(row.groupId).rows.push(row)
    }
    for (const [groupId, group] of byGroup) {
      const groupBody = el('div', { class: 'param-group-body' })
      const details = el('details', { class: 'param-group', open: '' }, [
        el('summary', {}, [
          el('span', { text: group.name }),
          el('span', { class: 'param-count', text: String(group.rows.length) }),
        ]),
        groupBody,
      ])
      for (const row of group.rows) {
        groupBody.append(parameterRow(row))
      }
      paramHost.append(details)
    }
    if (!rows.length) {
      paramHost.append(el('div', { class: 'empty', text: '这个模型没有暴露参数表。' }))
    }

    const parts = model.display?.parts || []
    partHost.replaceChildren()
    for (const part of parts) {
      partHost.append(partRow(part))
    }
    if (!parts.length) {
      partHost.append(el('div', {
        class: 'empty',
        text: legacy
          ? 'Cubism 2.1 的核心只支持按 id 读写，没有可枚举的参数/部件表。用「动作调试」试播动作。'
          : '这个模型没有 cdi3 部件表。',
      }))
    }
    filterRows()
  }

  function parameterRow(row) {
    const initial = params.player.getParameterValue?.(row.id) ?? row.default
    const pinned = params.pins.has(row.id)
    const valueLabel = el('span', { class: 'param-value', text: initial.toFixed(2) })
    const slider = el('input', {
      type: 'range',
      class: 'param-slider',
      min: String(row.min),
      max: String(row.max),
      step: String(paramStep(row.min, row.max)),
      value: String(pinned ? params.pins.get(row.id) : initial),
    })
    const lock = el('input', {
      type: 'checkbox', class: 'param-lock', title: '锁定后动作/物理不再改写这个参数',
      checked: pinned ? 'checked' : null,
    })
    const reset = el('button', {
      class: 'param-reset',
      title: '回到模型默认值',
      text: '↺',
      onclick: (event) => {
        event.stopPropagation()
        slider.value = String(row.default)
        apply(row.default)
      },
    })
    const node = el('div', { class: 'param-row' }, [
      el('div', { class: 'param-head' }, [
        el('span', { class: 'param-name', text: row.name, title: row.id }),
        el('span', { class: 'param-id', text: row.id }),
        valueLabel,
        reset,
        lock,
      ]),
      slider,
    ])
    node.dataset.search = `${row.name} ${row.id} ${row.groupName}`.toLowerCase()

    const apply = (value) => {
      valueLabel.textContent = Number(value).toFixed(2)
      params.player.pinParameter(row.id, Number(value))
      params.pins.set(row.id, Number(value))
      updatePinLine()
    }

    // Touching a slider means "hold this value": a one-off write would be
    // overwritten by the motion/physics pass on the very next frame, so the
    // handle would look dead. Locking on first interaction keeps the checkbox
    // honest about what the model is actually doing.
    const hold = () => {
      if (lock.checked) return
      lock.checked = true
      node.classList.add('pinned')
    }
    slider.addEventListener('input', () => {
      hold()
      apply(slider.value)
    })
    lock.addEventListener('change', () => {
      if (lock.checked) {
        params.player.pinParameter(row.id, Number(slider.value))
        params.pins.set(row.id, Number(slider.value))
      } else {
        params.player.unpinParameter(row.id)
        params.pins.delete(row.id)
      }
      node.classList.toggle('pinned', lock.checked)
      updatePinLine()
    })
    node.classList.toggle('pinned', pinned)
    params.rows.set(`p:${row.id}`, { slider, valueLabel, lock })
    return node
  }

  function partRow(part) {
    const initial = params.player.getPartOpacity?.(part.id) ?? 1
    const valueLabel = el('span', { class: 'param-value', text: initial.toFixed(2) })
    const slider = el('input', {
      type: 'range',
      class: 'param-slider',
      min: '0', max: '1', step: '0.01',
      value: String(initial),
    })
    const node = el('div', { class: 'param-row' }, [
      el('div', { class: 'param-head' }, [
        el('span', { class: 'param-name', text: part.name, title: part.id }),
        el('span', { class: 'param-id', text: part.id }),
        valueLabel,
      ]),
      slider,
    ])
    node.dataset.search = `${part.name} ${part.id}`.toLowerCase()
    slider.addEventListener('input', () => {
      valueLabel.textContent = Number(slider.value).toFixed(2)
      params.player.pinPart(part.id, Number(slider.value))
    })
    slider.addEventListener('dblclick', () => {
      slider.value = '1'
      valueLabel.textContent = '1.00'
      params.player.unpinPart(part.id)
      params.player.pinPart(part.id, 1)
    })
    params.rows.set(`part:${part.id}`, { slider, valueLabel, lock: null })
    return node
  }

  function updatePinLine() {
    pinLine.textContent = `锁定 ${params.pins.size}`
  }

  function filterRows() {
    const query = search.value.trim().toLowerCase()
    const pinnedOnly = onlyPinned.checked
    for (const row of paramHost.querySelectorAll('.param-row')) {
      const id = row.querySelector('.param-id')?.textContent || ''
      const hit = (!query || row.dataset.search.includes(query))
        && (!pinnedOnly || params.pins.has(id))
      row.classList.toggle('hidden', !hit)
    }
    for (const group of paramHost.querySelectorAll('.param-group')) {
      const visible = [...group.querySelectorAll('.param-row')].some((row) => !row.classList.contains('hidden'))
      group.classList.toggle('hidden', !visible)
    }
    for (const row of partHost.querySelectorAll('.param-row')) {
      const hit = !query || row.dataset.search.includes(query)
      row.classList.toggle('hidden', !hit)
    }
  }

  function resetPins() {
    params.player?.clearPins?.()
    params.pins.clear()
    buildRows()
    updatePinLine()
    toast('已解除全部锁定')
  }

  async function copySnapshot() {
    const snapshot = {
      model: model.id,
      parameters: params.player?.getPinnedParameters?.() || {},
      parts: params.player?.getPinnedParts?.() || {},
    }
    try {
      await navigator.clipboard.writeText(JSON.stringify(snapshot, null, 2))
      toast('参数快照已复制')
    } catch {
      toast('浏览器不允许写剪贴板')
    }
  }

  search.addEventListener('input', filterRows)
  onlyPinned.addEventListener('change', filterRows)
  tracking.addEventListener('change', () => {
    params.player?.setPointerTracking?.(tracking.checked)
  })
  stageSelect.addEventListener('change', () => {
    params.stageId = stageSelect.value
    renderParams()
  })

  /* ---- boot ---- */
  const legacy = model.format === 'cubism2'
  ensureCubismCore(legacy)
    .then(async () => {
      if (currentView !== 'params') return
      const { CubismStage } = await import(
        legacy ? '/assets/cubism/cubism2.js' : '/assets/cubism/cubism.js'
      )
      if (!CubismStage.isSupported()) {
        stateLine.textContent = '这个浏览器没有 WebGL2'
        return
      }
      const player = new CubismStage(canvas)
      params.player = player
      params.stageId = stageSelect.value
      params.modelId = model.id
      if (legacy) {
        player.setLegacyParameterIds?.((model.display?.parameters || []).map((item) => item.id))
      }
      await player.load(model.url, { mapping: model.mapping, view: model.view })
      // The operator may have switched pages while the model was loading; that
      // already destroyed this instance, so do not resurrect it.
      if (currentView !== 'params' || params.player !== player) return
      player.setPointerTracking(tracking.checked)
      player.setView?.({ fit: 'contain', zoom: 1, offsetX: 0, offsetY: 0 })
      buildRows()
      stateLine.textContent = `${model.format} · ${model.name}`
      params.timer = setInterval(() => {
        if (!params.player) return
        pinLine.textContent = `锁定 ${params.pins.size}`
        // Unlocked rows follow the live core, so the readout never claims a
        // value the model is no longer using (motion, physics and eye blink all
        // keep moving these). Touching a slider pins it, so this stops then.
        for (const [key, row] of params.rows) {
          if (row.lock?.checked) continue
          const id = key.slice(key.indexOf(':') + 1)
          const value = key.startsWith('part:')
            ? params.player.getPartOpacity?.(id)
            : params.player.getParameterValue?.(id)
          if (typeof value !== 'number' || !Number.isFinite(value)) continue
          row.slider.value = String(value)
          row.valueLabel.textContent = value.toFixed(2)
        }
      }, 500)
    })
    .catch((error) => {
      stateLine.textContent = `加载失败：${error.message}`
    })
}

export { disposeParams, paramStep, parameterRows, params, renderParams }
