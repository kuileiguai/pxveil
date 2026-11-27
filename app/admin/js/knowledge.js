/* 知识库: uploaded documents that get retrieved into the prompt. */

import { $, api, el, pill, toast } from './core.js'
import { field, formValues, input, openModal } from './modal.js'
import { knowledgeCache, setKnowledgeCache } from './state.js'
async function renderKnowledge() {
  const host = $('view-knowledge')
  host.replaceChildren(el('div', { class: 'empty', text: '加载中…' }))
  try {
    setKnowledgeCache(await api('/admin/api/knowledge'))
  } catch (error) {
    host.replaceChildren(el('div', { class: 'empty', text: `加载失败：${error.message}` }))
    return
  }
  const { documents, stats } = knowledgeCache
  host.replaceChildren()

  host.append(el('div', { class: 'stat-row' }, [
    statTile('资料', stats.documents),
    statTile('分段', stats.chunks),
    statTile('字数', stats.chars),
  ]))

  host.append(el('div', { class: 'search-bar' }, [
    el('input', {
      id: 'kb-query', type: 'search', placeholder: '输入问题，测试能检索到什么…',
      onkeydown: (event) => { if (event.key === 'Enter') runKbSearch() },
    }),
    el('button', { class: 'btn', text: '检索测试', onclick: runKbSearch }),
  ]))
  host.append(el('div', { id: 'kb-hits' }))

  host.append(el('h3', { class: 'section-title', text: '资料列表' }))
  if (!documents.length) {
    host.append(el('div', { class: 'empty', text: '还没有资料。上传 .txt / .md，或直接粘贴文本。' }))
    return
  }
  const table = el('table', { class: 'table' }, [
    el('thead', {}, [el('tr', {}, [
      el('th', { text: '标题' }), el('th', { text: '字数' }), el('th', { text: '分段' }), el('th', { text: '' }),
    ])]),
  ])
  const tbody = el('tbody')
  for (const doc of documents) {
    tbody.append(el('tr', {}, [
      el('td', { text: doc.title }),
      el('td', { text: String(doc.chars) }),
      el('td', { text: String(doc.chunks) }),
      el('td', {}, [
        el('button', {
          class: 'btn tiny danger', text: '删除',
          onclick: async () => {
            if (!confirm(`删除资料「${doc.title}」？`)) return
            await api(`/admin/api/knowledge/${doc.id}`, { method: 'DELETE' })
            toast('已删除')
            renderKnowledge()
          },
        }),
      ]),
    ]))
  }
  table.append(tbody)
  host.append(table)
}

function statTile(label, value) {
  return el('div', { class: 'stat' }, [
    el('span', { class: 'stat-label', text: label }),
    el('strong', { class: 'stat-value', text: String(value) }),
  ])
}

async function runKbSearch() {
  const query = $('kb-query')?.value?.trim()
  const host = $('kb-hits')
  if (!host) return
  if (!query) {
    host.replaceChildren()
    return
  }
  try {
    const result = await api(`/admin/api/knowledge/search?q=${encodeURIComponent(query)}&limit=5`)
    if (!result.hits.length) {
      host.replaceChildren(el('div', { class: 'empty', text: '没有命中任何段落。' }))
      return
    }
    host.replaceChildren(...result.hits.map((hit) =>
      el('div', { class: 'hit' }, [
        el('div', { class: 'hit-head' }, [
          el('strong', { text: hit.title }),
          pill(`${Math.round(hit.score * 100)}%`, hit.score > 0.6 ? 'ok' : 'warn'),
        ]),
        el('p', { text: hit.text }),
      ])
    ))
  } catch (error) {
    host.replaceChildren(el('div', { class: 'empty', text: `检索失败：${error.message}` }))
  }
}

function newKnowledge() {
  const body = el('div', {}, [
    field('标题', input('title', '')),
    field('内容', el('textarea', { name: 'text', rows: '10', placeholder: '粘贴资料正文…' }),
      '按句子自动分段，回答时会检索最相关的几段。'),
  ])
  openModal('新增资料', body, async () => {
    const values = formValues(body)
    if (!values.text?.trim()) throw new Error('内容不能为空')
    await api('/admin/api/knowledge', { method: 'POST', body: JSON.stringify(values) })
    await renderKnowledge()
    toast('已加入知识库')
  })
}

function uploadKnowledge() {
  const fileInput = el('input', { type: 'file', accept: '.txt,.md,.csv,.json' })
  const titleInput = input('title', '')
  const body = el('div', {}, [
    field('文件', fileInput, '支持 .txt / .md / .csv / .json'),
    field('标题（可留空）', titleInput),
  ])
  openModal('上传资料', body, async () => {
    const file = fileInput.files?.[0]
    if (!file) throw new Error('请选择一个文件')
    const form = new FormData()
    form.append('file', file)
    const query = titleInput.value ? `?title=${encodeURIComponent(titleInput.value)}` : ''
    const response = await fetch(`/admin/api/knowledge/upload${query}`, { method: 'POST', body: form })
    if (!response.ok) {
      const payload = await response.json().catch(() => null)
      throw new Error(payload?.detail || '上传失败')
    }
    await renderKnowledge()
    toast('已加入知识库')
  })
}

export { newKnowledge, renderKnowledge, runKbSearch, statTile, uploadKnowledge }
