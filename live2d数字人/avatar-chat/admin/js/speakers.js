/* 声纹: locally enrolled speaker profiles. */

import { $, api, el, pill, toast } from './core.js'
import { field, formValues, input, openModal, select } from './modal.js'
import { data } from './state.js'
async function renderSpeakers() {
  const host = $('view-speakers')
  host.replaceChildren()
  const runtime = data.voiceRuntime || {}
  if (!runtime.speakerReady) {
    host.append(el('div', { class: 'empty', text: `⚠ ${runtime.speakerError || '本机还没装声纹模型。'} 装好后才能注册声纹。` }))
  }
  const speakers = data.speakers || []
  if (!speakers.length) {
    host.append(el('div', { class: 'empty', text: '还没有声纹。注册主人后，可让操控类指令只认主人。' }))
    return
  }
  const grid = el('div', { class: 'grid' })
  for (const person of speakers) {
    grid.append(el('div', { class: 'card' }, [
      el('div', { class: 'card-head' }, [
        el('strong', { text: person.name }),
        pill(person.role === 'owner' ? '主人' : '访客', person.role === 'owner' ? 'ok' : ''),
      ]),
      el('div', { class: 'card-meta' }, [
        el('span', { text: person.hasEmbedding ? `声纹 ${person.embeddingDim} 维` : '无声纹' }),
        el('span', { text: `${person.samples || 0} 条样本` }),
      ]),
      el('div', { class: 'card-actions' }, [
        el('button', { class: 'btn tiny', text: '编辑', onclick: () => editSpeaker(person) }),
        el('button', {
          class: 'btn tiny danger', text: '删除',
          onclick: async () => {
            if (!confirm(`删除声纹「${person.name}」？`)) return
            await api(`/admin/api/speakers/${person.id}`, { method: 'DELETE' })
            await refresh()
            toast('已删除')
          },
        }),
      ]),
    ]))
  }
  host.append(grid)
}

function enrollSpeaker() {
  const nameInput = input('name', '')
  const roleSelect = select('role', [['guest', '访客'], ['owner', '主人']], 'guest')
  const fileInput = el('input', { type: 'file', accept: 'audio/*', name: 'file' })
  const body = el('div', {}, [
    field('姓名', nameInput),
    field('角色', roleSelect, '主人的操控类指令才会被响应（需要在舞台里开「仅响应主人」）。'),
    field('本人语音', fileInput, '录一段本人说话（几秒即可）。声纹在本机提取，不上传。'),
  ])
  openModal('注册声纹', body, async () => {
    const name = nameInput.value.trim()
    if (!name) throw new Error('请填姓名')
    const file = fileInput.files?.[0]
    if (!file) throw new Error('请选择一段语音')
    const form = new FormData()
    form.append('file', file)
    const query = `name=${encodeURIComponent(name)}&role=${encodeURIComponent(roleSelect.value)}`
    const response = await fetch(`/admin/api/speakers/enroll?${query}`, { method: 'POST', body: form })
    const payload = await response.json().catch(() => null)
    if (!response.ok) throw new Error(payload?.detail || '注册失败')
    await refresh()
    toast('声纹已注册')
  })
}

function editSpeaker(person) {
  const body = el('div', {}, [
    field('姓名', input('name', person.name || '')),
    field('角色', select('role', [['guest', '访客'], ['owner', '主人']], person.role || 'guest')),
  ])
  openModal(`编辑 ${person.name}`, body, async () => {
    const values = formValues(body)
    if (!values.name.trim()) throw new Error('请填姓名')
    await api(`/admin/api/speakers/${person.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ name: values.name.trim(), role: values.role }),
    })
    await refresh()
    toast('已保存')
  })
}

export { editSpeaker, enrollSpeaker, renderSpeakers }
