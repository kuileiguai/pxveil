/* 互动规则: keyword hits that answer before the model does. */

import { $, api, el, pill, toast } from './core.js'
import { ACTION_LABELS, EXPRESSION_LABELS } from './labels.js'
import { modelById } from './lookups.js'
import { field, formValues, input, openModal, select, textarea } from './modal.js'
import { data, rulesCache, setRulesCache } from './state.js'
async function renderRules() {
  const host = $('view-rules')
  host.replaceChildren(el('div', { class: 'empty', text: '加载中…' }))
  try {
    setRulesCache(await api('/admin/api/rules'))
  } catch (error) {
    host.replaceChildren(el('div', { class: 'empty', text: `加载失败：${error.message}` }))
    return
  }
  const rules = rulesCache.rules || []
  host.replaceChildren()
  if (!rules.length) {
    host.append(el('div', { class: 'empty', text: '还没有规则。加一条「用户说 X 就回 Y」。' }))
    return
  }
  const table = el('table', { class: 'table' }, [
    el('thead', {}, [el('tr', {}, [
      el('th', { text: '规则' }), el('th', { text: '关键词' }), el('th', { text: '回复' }),
      el('th', { text: '优先级' }), el('th', { text: '状态' }), el('th', { text: '' }),
    ])]),
  ])
  const tbody = el('tbody')
  for (const rule of rules) {
    tbody.append(el('tr', {}, [
      el('td', { text: rule.name }),
      el('td', { text: (rule.keywords || []).join('、') }),
      el('td', { text: rule.reply }),
      el('td', { text: String(rule.priority ?? 0) }),
      el('td', {}, [rule.enabled === false ? pill('停用', 'bad') : pill('启用', 'ok')]),
      el('td', {}, [
        el('button', { class: 'btn tiny', text: '编辑', onclick: () => editRule(rule) }),
        el('button', {
          class: 'btn tiny danger', text: '删除',
          onclick: async () => {
            if (!confirm(`删除规则「${rule.name}」？`)) return
            await api(`/admin/api/rules/${rule.id}`, { method: 'DELETE' })
            toast('已删除')
            renderRules()
          },
        }),
      ]),
    ]))
  }
  table.append(tbody)
  host.append(table)
}

function ruleForm(rule) {
  const expressionOptions = [['', '— 不变 —'], ...Object.entries(EXPRESSION_LABELS)]
  // Only offer what the bound model can actually perform; a Haru model has no
  // "摇头", so listing it would let an operator write a rule that silently
  // does nothing.
  const stage = data.stages?.[0] || {}
  const model = modelById(stage.modelId)
  const available = new Set([
    ...(model?.mapping?.actions ? Object.keys(model.mapping.actions).filter((k) => model.mapping.actions[k]) : []),
    ...(model?.motions || []).map((m) => m.word).filter(Boolean),
  ])
  const actionOptions = Object.entries(ACTION_LABELS).filter(
    ([value]) => available.size === 0 || available.has(value)
  )
  const selectedActions = new Set(rule?.actions || [])
  const actionBoxes = actionOptions.map(([value, label]) =>
    el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'actions', value, checked: selectedActions.has(value) ? 'checked' : null }),
      el('span', { text: label }),
    ])
  )
  return el('div', {}, [
    field('规则名', input('name', rule?.name || '')),
    field('关键词', input('keywords', (rule?.keywords || []).join('，')),
      '用逗号分隔，命中任意一个就触发。'),
    field('匹配方式', select('match', [['contains', '包含'], ['exact', '完全相等'], ['prefix', '开头是']], rule?.match || 'contains')),
    field('回复内容', textarea('reply', rule?.reply || '', { rows: '3' }), '可以带 [smile] [nod] 这类标签。'),
    field('表情', select('expression', expressionOptions, rule?.expression || '')),
    field('动作', el('div', { class: 'check-row' }, actionBoxes)),
    field('冷却（秒）', input('cooldown', String(rule?.cooldown ?? 0)), '0 表示每次都触发。'),
    field('优先级', input('priority', String(rule?.priority ?? 0)), '数字大的先匹配。'),
    field('启用', el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'enabled', checked: rule?.enabled === false ? null : 'checked' }),
      el('span', { text: '启用这条规则' }),
    ])),
  ])
}

function newRule() {
  const body = ruleForm(null)
  openModal('新增规则', body, async () => {
    const values = formValues(body)
    values.keywords = String(values.keywords || '').split(/[,，]/).map((s) => s.trim()).filter(Boolean)
    values.actions = [...body.querySelectorAll('input[name="actions"]:checked')].map((n) => n.value)
    values.enabled = Boolean(body.querySelector('input[name="enabled"]')?.checked)
    values.cooldown = Number(values.cooldown) || 0
    values.priority = Number(values.priority) || 0
    await api('/admin/api/rules', { method: 'POST', body: JSON.stringify(values) })
    await renderRules()
    toast('规则已创建')
  })
}

function editRule(rule) {
  const body = ruleForm(rule)
  openModal(`编辑 ${rule.name}`, body, async () => {
    const values = formValues(body)
    values.keywords = String(values.keywords || '').split(/[,，]/).map((s) => s.trim()).filter(Boolean)
    values.actions = [...body.querySelectorAll('input[name="actions"]:checked')].map((n) => n.value)
    values.enabled = Boolean(body.querySelector('input[name="enabled"]')?.checked)
    values.cooldown = Number(values.cooldown) || 0
    values.priority = Number(values.priority) || 0
    await api(`/admin/api/rules/${rule.id}`, { method: 'PATCH', body: JSON.stringify(values) })
    await renderRules()
    toast('已保存')
  })
}

export { editRule, newRule, renderRules, ruleForm }
