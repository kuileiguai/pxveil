/* 术语表: brand terms that feed ASR hotwords and translation. */

import { $, api, el, pill, toast } from './core.js'
import { field, formValues, input, openModal, textarea } from './modal.js'
import { data } from './state.js'
async function renderGlossary() {
  const host = $('view-glossary')
  host.replaceChildren()
  const terms = data.glossary || []
  if (!terms.length) {
    host.append(el('div', { class: 'empty', text: '还没有术语。加一条品牌名 / 专名，自动补 ASR 热词并约束外译。' }))
    return
  }
  const table = el('table', { class: 'table' }, [
    el('thead', {}, [el('tr', {}, [
      el('th', { text: '术语' }), el('th', { text: '别名' }), el('th', { text: '外译' }),
      el('th', { text: '备注' }), el('th', { text: '状态' }), el('th', { text: '' }),
    ])]),
  ])
  const tbody = el('tbody')
  for (const term of terms) {
    const translations = Object.entries(term.translations || {})
      .map(([lang, text]) => `${lang}: ${text}`).join('　')
    tbody.append(el('tr', {}, [
      el('td', { text: term.term }),
      el('td', { text: (term.aliases || []).join('、') }),
      el('td', { text: translations || '—' }),
      el('td', { text: term.note || '' }),
      el('td', {}, [term.enabled === false ? pill('停用', 'bad') : pill('启用', 'ok')]),
      el('td', {}, [
        el('button', { class: 'btn tiny', text: '编辑', onclick: () => editGlossary(term) }),
        el('button', {
          class: 'btn tiny danger', text: '删除',
          onclick: async () => {
            if (!confirm(`删除术语「${term.term}」？`)) return
            await api(`/admin/api/glossary/${term.id}`, { method: 'DELETE' })
            await refresh()
            toast('已删除')
          },
        }),
      ]),
    ]))
  }
  table.append(tbody)
  host.append(table)
}

function glossaryForm(term) {
  const translationsText = Object.entries(term?.translations || {})
    .map(([lang, text]) => `${lang}=${text}`).join('\n')
  return el('div', {}, [
    field('术语', input('term', term?.term || ''), '品牌名 / 产品名 / 人名等专名。'),
    field('别名', input('aliases', (term?.aliases || []).join('，')),
      '用逗号分隔。别名也会进 ASR 热词表。'),
    field('外译', textarea('translations', translationsText, { rows: '3' }),
      '每行一条：语言码=官方外文名，如 en=Big Fat Fish。翻译时强制用这个名字。'),
    field('备注', input('note', term?.note || '')),
    field('启用', el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'enabled', checked: term?.enabled === false ? null : 'checked' }),
      el('span', { text: '启用这条术语' }),
    ])),
  ])
}

function glossaryPayload(body) {
  const values = formValues(body)
  const translations = {}
  for (const line of String(values.translations || '').split('\n')) {
    const index = line.indexOf('=')
    if (index < 0) continue
    const lang = line.slice(0, index).trim()
    const text = line.slice(index + 1).trim()
    if (lang && text) translations[lang] = text
  }
  return {
    term: String(values.term || '').trim(),
    aliases: String(values.aliases || '').split(/[,，]/).map((s) => s.trim()).filter(Boolean),
    translations,
    note: String(values.note || '').trim(),
    enabled: Boolean(body.querySelector('input[name="enabled"]')?.checked),
  }
}

function newGlossary() {
  const body = glossaryForm(null)
  openModal('新术语', body, async () => {
    const payload = glossaryPayload(body)
    if (!payload.term) throw new Error('请填术语')
    await api('/admin/api/glossary', { method: 'POST', body: JSON.stringify(payload) })
    await refresh()
    toast('术语已创建')
  })
}

function editGlossary(term) {
  const body = glossaryForm(term)
  openModal(`编辑 ${term.term}`, body, async () => {
    const payload = glossaryPayload(body)
    if (!payload.term) throw new Error('请填术语')
    await api(`/admin/api/glossary/${term.id}`, { method: 'PATCH', body: JSON.stringify(payload) })
    await refresh()
    toast('已保存')
  })
}

export { editGlossary, glossaryForm, glossaryPayload, newGlossary, renderGlossary }
