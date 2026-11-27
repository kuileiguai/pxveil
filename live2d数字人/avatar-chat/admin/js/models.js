/* 模型库: upload packs, map business words to model ids, set framing. */

import { $, api, el, pill, toast } from './core.js'
import { ACTION_LABELS, EXPRESSION_LABELS } from './labels.js'
import { field, formValues, input, openModal, select } from './modal.js'
import { data } from './state.js'
function renderModels() {
  const host = $('view-models')
  host.replaceChildren()
  if (!data.models.length) {
    host.append(el('div', { class: 'empty', text: '还没有模型。上传一个 .zip（含 model3.json 或 model.json）。' }))
    return
  }
  const grid = el('div', { class: 'grid' })
  for (const model of data.models) {
    const mapped = Object.keys(model.mapping?.expressions || {}).length
    const card = el('div', { class: 'card' }, [
      el('div', {
        class: 'thumb',
        style: model.cover ? `background-image:url('${model.cover}')` : '',
      }),
      el('div', { class: 'card-head' }, [
        el('strong', { text: model.name }),
        pill(model.format, model.format === 'cubism' ? 'ok' : ''),
      ]),
      el('div', { class: 'card-meta' }, [
        el('span', { text: `${(model.expressions || []).length} 个表情` }),
        el('span', { text: `${(model.motionGroups || []).length} 个动作组` }),
        el('span', { text: model.lipsync ? '有口型' : '无口型' }),
      ]),
      el('div', { class: 'card-meta' }, [
        el('span', { text: `语义映射 ${mapped} 项` }),
      ]),
      el('div', { class: 'card-actions' }, [
        el('button', { class: 'btn tiny', text: '映射', onclick: () => editMapping(model) }),
        el('button', { class: 'btn tiny', text: '动作名', onclick: () => editMotionLabels(model) }),
        el('button', { class: 'btn tiny', text: '构图', onclick: () => editView(model) }),
        el('button', { class: 'btn tiny danger', text: '删除', onclick: () => removeModel(model) }),
      ]),
    ])
    grid.append(card)
  }
  host.append(grid)
}

function uploadModel() {
  const fileInput = el('input', { type: 'file', accept: '.zip', name: 'file' })
  const idInput = input('modelId', '', { placeholder: '留空则用文件名' })
  const body = el('div', {}, [
    field('模型包（.zip）', fileInput, 'Cubism Editor 导出后，把 model3.json 所在文件夹压成 zip。'),
    field('模型 id', idInput, '只能用字母、数字、下划线和短横线。'),
  ])
  openModal('上传模型', body, async () => {
    const file = fileInput.files?.[0]
    if (!file) throw new Error('请选择文件')
    const form = new FormData()
    form.append('file', file)
    const response = await fetch(`/admin/api/models?model_id=${encodeURIComponent(idInput.value)}`, {
      method: 'POST',
      body: form,
    })
    const text = await response.text()
    if (!response.ok) throw new Error(text)
    await refresh()
    toast('模型已上传')
  })
}

function editMapping(model) {
  const mapping = model.mapping || { expressions: {}, actions: {} }
  const expressionIds = ['', ...(model.expressions || []).map((item) => item.id)]
  const motions = model.motions || []
  // Offer concrete motions, not just groups: a group like TapBody can hold a
  // wave and a bow, so mapping "nod" to the group alone plays a random one.
  const motionOptions = [
    ['', '— 不映射 —'],
    ...motions
      .filter((item) => !item.idle)
      .map((item) => [item.id, `${item.label || item.id}（${item.id}）`]),
  ]
  const body = el('div', {}, [
    el('p', { class: 'hint', text: '业务代码只用 smile / nod 这类稳定语义。这里把它们映射到这个模型自己的 id。动作可以精确到某一个 motion，避免一个组里随机播。' }),
    ...Object.keys(EXPRESSION_LABELS).map((word) =>
      field(
        `表情 ${word}（${EXPRESSION_LABELS[word]}）`,
        select(`expr_${word}`, expressionIds.map((id) => [id, id || '— 不映射 —']), mapping.expressions?.[word] || ''),
      ),
    ),
    ...Object.keys(ACTION_LABELS).map((word) =>
      field(
        `动作 ${word}（${ACTION_LABELS[word]}）`,
        select(`act_${word}`, motionOptions, mapping.actions?.[word] || ''),
      ),
    ),
  ])
  openModal(`映射 · ${model.name}`, body, async () => {
    const values = formValues(body)
    const next = { expressions: {}, actions: {} }
    for (const word of Object.keys(EXPRESSION_LABELS)) {
      const value = values[`expr_${word}`]
      if (value) next.expressions[word] = value
    }
    for (const word of Object.keys(ACTION_LABELS)) {
      const value = values[`act_${word}`]
      if (value) next.actions[word] = value
    }
    await api(`/admin/api/models/${model.id}`, { method: 'PATCH', body: JSON.stringify({ mapping: next }) })
    await refresh()
    toast('映射已保存')
  })
}

function editMotionLabels(model) {
  const labels = model.motionLabels || {}
  const motions = (model.motions || []).filter((item) => !item.idle)
  if (!motions.length) {
    toast('这个模型没有可命名的动作')
    return
  }
  const body = el('div', {}, [
    el('p', { class: 'hint', text: 'Cubism 导出的动作通常只有文件名，观众看不出是什么。给它们起个中文名，舞台左下角就按这里显示。' }),
    ...motions.map((item) =>
      field(
        `${item.id}`,
        input(`motion_${item.id}`, labels[item.id] || '', { placeholder: item.label || item.id }),
        item.file || '',
      ),
    ),
  ])
  openModal(`动作命名 · ${model.name}`, body, async () => {
    const values = formValues(body)
    const next = {}
    for (const item of motions) {
      const value = String(values[`motion_${item.id}`] || '').trim()
      if (value) next[item.id] = value
    }
    await api(`/admin/api/models/${model.id}`, { method: 'PATCH', body: JSON.stringify({ motionLabels: next }) })
    await refresh()
    toast('动作名已保存')
  })
}

function editView(model) {
  const view = model.view || {}
  const body = el('div', {}, [
    el('p', { class: 'hint', text: 'Cubism 模型的画布尺寸千差万别，缩放和位置要按模型调。改完刷新舞台即可看到。' }),
    field(
      '填充方式',
      select('fit', [['cover', '铺满（会裁掉边缘）'], ['contain', '完整显示（可能留白）']], view.fit || 'cover'),
      'cover 适合半身说话，contain 适合展示全身。',
    ),
    field('缩放', input('zoom', view.zoom ?? 1, { type: 'number', step: '0.05', min: '0.1', max: '5' }), '1 = 自动铺满。调大就是拉近。'),
    field('水平偏移', input('offsetX', view.offsetX ?? 0, { type: 'number', step: '0.02' }), '相对画布宽度的比例，0.1 表示右移 10%。'),
    field('垂直偏移', input('offsetY', view.offsetY ?? 0, { type: 'number', step: '0.02' }), '相对画布高度的比例，正值向下。'),
  ])
  openModal(`构图 · ${model.name}`, body, async () => {
    const values = formValues(body)
    const next = {
      fit: values.fit === 'contain' ? 'contain' : 'cover',
      zoom: Number(values.zoom) || 1,
      offsetX: Number(values.offsetX) || 0,
      offsetY: Number(values.offsetY) || 0,
    }
    await api(`/admin/api/models/${model.id}`, { method: 'PATCH', body: JSON.stringify({ view: next }) })
    await refresh()
    toast('构图已保存')
  })
}

async function removeModel(model) {
  if (!confirm(`删除模型「${model.name}」？文件也会一起删掉。`)) return
  await api(`/admin/api/models/${model.id}`, { method: 'DELETE' })
  await refresh()
  toast('已删除')
}

export { editMapping, editMotionLabels, editView, removeModel, renderModels, uploadModel }
