/* 供应商共用件：卡片、表单、增删改。

   三个子页面（识别 / 合成 / 大模型）各自组装，这里只放它们都要用的东西。
   表单字段一律来自 vendor.fields，测试面板来自 vendor.test —— 加一家供应商
   不需要动任何视图代码。 */

import { api, el, pill, toast } from './core.js'
import { KIND_LABELS } from './labels.js'
import { providersOf } from './lookups.js'
import { field, formValues, input, openModal, select } from './modal.js'
import { data } from './state.js'
import { refresh } from './views.js'

const KIND_VIEWS = { asr: 'asr', tts: 'tts', llm: 'llm' }

function vendorOf(record) {
  return (data.catalog?.vendors || []).find((item) => item.id === record.vendor)
}

/** One kind's card grid. `extra` lets a view hang its own actions on a card. */
function providerGrid(kind, extra) {
  const records = providersOf(kind)
  const grid = el('div', { class: 'grid provider-grid' })
  if (!records.length) {
    grid.append(el('div', {
      class: 'empty',
      text: `还没有${KIND_LABELS[kind]}供应商。点右上角「+ 新供应商」选一家。`,
    }))
    return grid
  }
  for (const record of records) grid.append(providerCard(record, extra))
  return grid
}

function providerCard(record, extra) {
  const vendor = vendorOf(record)
  const meta = []
  if (record.model) meta.push(el('span', { text: record.model }))
  if (record.baseUrl) meta.push(el('span', { class: 'mono', text: record.baseUrl }))
  if (record.kind !== 'tts' && record.hasKey) meta.push(el('span', { text: '已配置密钥' }))
  const tone = record.usable ? 'ok' : record.enabled === false ? 'warn' : 'bad'
  const actions = [
    el('button', { class: 'btn tiny', text: '测试', onclick: () => testProvider(record) }),
    ...(extra ? extra(record) : []),
    el('button', { class: 'btn tiny', text: '编辑', onclick: () => editProvider(record) }),
    el('button', { class: 'btn tiny danger', text: '删除', onclick: () => removeProvider(record) }),
  ]
  return el('div', { class: 'card' }, [
    el('div', { class: 'card-head' }, [
      el('strong', { text: record.name || vendor?.label || record.id }),
      pill(record.usable ? '可用' : record.enabled === false ? '已停用' : '不可用', tone),
    ]),
    el('div', { class: 'card-meta' }, [
      el('span', { text: record.vendorLabel || record.vendor }),
      ...meta,
    ]),
    el('div', { class: 'card-actions' }, actions),
  ])
}

/** One form field per vendor-declared option, so the console never hard-codes
 *  a vendor's shape. */

function providerFields(vendor, record) {
  const nodes = []
  for (const item of vendor.fields || []) {
    const value = record?.[item.key] ?? item.default ?? ''
    let control
    if (item.kind === 'select') {
      control = select(item.key, item.options || [], value)
    } else if (item.kind === 'textarea') {
      control = el('textarea', { name: item.key, rows: '3' })
      control.value = value
    } else {
      control = input(item.key, item.kind === 'password' && record?.hasKey ? '' : value, {
        type: item.kind === 'password' ? 'password' : item.kind === 'number' ? 'number' : 'text',
        placeholder: item.kind === 'password' && record?.hasKey ? '留空表示不修改' : item.default || '',
      })
    }
    nodes.push(field(item.label + (item.required ? ' *' : ''), control, item.hint))
  }
  if (record) {
    nodes.push(
      field('状态', el('label', { class: 'check' }, [
        el('input', { type: 'checkbox', name: 'enabled', checked: record.enabled === false ? null : 'checked' }),
        el('span', { text: '启用' }),
      ])),
    )
  }
  return nodes
}

function newProvider(kind) {
  const catalog = data.catalog || { vendors: [] }
  const fixed = KIND_VIEWS[kind] ? kind : null
  const kinds = [['asr', '语音识别'], ['tts', '语音合成'], ['llm', '大模型']]
  const kindSelect = select('kind', kinds, fixed || 'asr')
  if (fixed) kindSelect.disabled = true
  const vendorSelect = select('vendor', [], '')
  const nameInput = input('name', '', { placeholder: '留空用供应商名称' })
  const fieldsHost = el('div', {})

  const vendorFor = (id) => (catalog.vendors || []).find((item) => item.id === id)

  const loadVendors = () => {
    const list = (catalog.vendors || []).filter((item) => item.kind === kindSelect.value)
    vendorSelect.replaceChildren()
    for (const item of list) vendorSelect.append(el('option', { value: item.id, text: item.label }))
    if (!list.length) vendorSelect.append(el('option', { value: '', text: '这一类还没有可用供应商' }))
    loadFields()
  }
  const loadFields = () => {
    const vendor = vendorFor(vendorSelect.value)
    fieldsHost.replaceChildren()
    if (!vendor) return
    if (vendor.hint) fieldsHost.append(el('p', { class: 'hint', style: 'margin-bottom:10px', text: vendor.hint }))
    fieldsHost.append(...providerFields(vendor, null))
  }
  kindSelect.addEventListener('change', loadVendors)
  vendorSelect.addEventListener('change', loadFields)

  const body = el('div', {}, [
    field('类别', kindSelect),
    field('供应商', vendorSelect),
    field('名称', nameInput, '给这家配置起个名字，例如「百炼 · 主账号」。'),
    fieldsHost,
  ])
  openModal('新供应商', body, async () => {
    const values = formValues(fieldsHost)
    const vendor = vendorFor(vendorSelect.value)
    if (!vendor) throw new Error('请选择供应商')
    const payload = {
      kind: kindSelect.value,
      vendor: vendor.id,
      name: nameInput.value.trim() || vendor.label,
      baseUrl: values.baseUrl ?? null,
      apiKey: values.apiKey || null,
      model: values.model ?? null,
      enabled: true,
    }
    for (const item of vendor.fields || []) {
      if (item.key in values && !['baseUrl', 'apiKey', 'model'].includes(item.key)) {
        payload[item.key] = values[item.key]
      }
    }
    await api('/admin/api/providers', { method: 'POST', body: JSON.stringify(payload) })
    await refresh()
    toast('供应商已创建')
  })
  loadVendors()
}

function editProvider(record) {
  const vendor = vendorOf(record)
  if (!vendor) {
    toast('这个供应商类型已不可用，删掉重配吧')
    return
  }
  const fieldsHost = el('div', {}, providerFields(vendor, record))
  const nameInput = input('name', record.name || '')
  const body = el('div', {}, [
    el('p', { class: 'hint', style: 'margin-bottom:10px', text: `${vendor.label} · ${KIND_LABELS[record.kind] || record.kind}` }),
    field('名称', nameInput),
    fieldsHost,
  ])
  openModal(`编辑 · ${record.name || vendor.label}`, body, async () => {
    const values = formValues(fieldsHost)
    const payload = {
      kind: record.kind,
      vendor: record.vendor,
      name: nameInput.value.trim() || vendor.label,
      baseUrl: values.baseUrl ?? null,
      apiKey: values.apiKey || null,
      model: values.model ?? null,
      enabled: Boolean(fieldsHost.querySelector('input[name="enabled"]')?.checked),
    }
    // Vendor-specific fields (AppID, GroupId, Cluster…) go back flat; the
    // server folds them into `options`. Dropping them here would silently
    // erase a provider's credentials on every save.
    for (const item of vendor.fields || []) {
      if (item.key in values && !['baseUrl', 'apiKey', 'model'].includes(item.key)) {
        payload[item.key] = values[item.key]
      }
    }
    await api(`/admin/api/providers/${record.id}`, { method: 'PATCH', body: JSON.stringify(payload) })
    await refresh()
    toast('已保存')
  })
}

async function testProvider(record) {
  toast('测试中…')
  try {
    const result = await api(`/admin/api/providers/${record.id}/test`, { method: 'POST' })
    toast(result.ok ? `可用：${String(result.reply).slice(0, 48)}` : `失败：${result.error}`)
  } catch (error) {
    toast(error.message)
  }
}

async function removeProvider(record) {
  if (!confirm(`删除供应商「${record.name || record.id}」？`)) return
  try {
    await api(`/admin/api/providers/${record.id}`, { method: 'DELETE' })
  } catch (error) {
    toast(error.message)
    return
  }
  await refresh()
  toast('已删除')
}

export {
  editProvider,
  newProvider,
  providerCard,
  providerFields,
  providerGrid,
  removeProvider,
  testProvider,
  vendorOf,
}
