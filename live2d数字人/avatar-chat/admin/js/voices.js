/* 音色: the concrete voices under a TTS provider.

   `voiceSection` is the reusable half — the 语音合成 page embeds it under its
   provider cards, so voices live next to the vendor that produces them. */

import { api, el, pill, toast } from './core.js'
import { EMOTION_LABELS } from './labels.js'
import { preferMandarin, providerById, providersOf } from './lookups.js'
import { field, formValues, input, openModal, select } from './modal.js'
import { data } from './state.js'
import { refresh } from './views.js'

function voiceSection() {
  const host = el('div', {})
  const tts = providersOf('tts')
  const badges = el('div', { class: 'card-meta' }, tts.map((record) =>
    pill(`${record.name}${record.usable ? '' : ' · 不可用'}`, record.usable ? 'ok' : 'bad'),
  ))
  host.append(el('div', { style: 'margin-bottom:14px' }, [badges]))
  if (!data.voices.length) {
    host.append(el('div', { class: 'empty', text: '还没有音色。点右上角新建，从语音供应商的音色列表里挑一个。' }))
    return host
  }
  const grid = el('div', { class: 'grid' })
  for (const voice of data.voices) {
    const provider = providerById(voice.providerId)
    grid.append(el('div', { class: 'card' }, [
      el('div', { class: 'card-head' }, [el('strong', { text: voice.name }), pill(provider?.name || voice.providerId || '—')]),
      el('div', { class: 'card-meta' }, [
        el('span', { text: voice.voice || '供应商默认' }),
        el('span', { text: `语速 ${voice.rate || '默认'}` }),
        el('span', { text: emotionStyleCount(voice) ? `情感 ${emotionStyleCount(voice)} 档` : '无情感' }),
      ]),
      el('div', { class: 'card-actions' }, [
        el('button', { class: 'btn tiny', text: '试听', onclick: () => previewVoice(voice) }),
        el('button', { class: 'btn tiny', text: '编辑', onclick: () => editVoice(voice) }),
        el('button', { class: 'btn tiny danger', text: '删除', onclick: () => removeVoice(voice) }),
      ]),
    ]))
  }
  host.append(grid)
  return host
}

function emotionStyleCount(voice) {
  return Object.keys(voice?.emotion?.styles || {}).length
}

/** A6 情感风格映射编辑器：情感词 → 厂商 style 参数。返回 {node, read}。
 *  Edge/SAPI 无情感控制，留空即可；换 CosyVoice 等引擎时只改这张映射。 */

function emotionStylesEditor(styles = {}) {
  const node = el('div', { class: 'emotion-styles' })
  const addRow = (key = '', value = '') => {
    const keySelect = select('emotionKey', Object.entries(EMOTION_LABELS), key)
    const valueInput = input('emotionValue', value, { placeholder: '厂商 style，如 cheerful' })
    const row = el('div', { class: 'emotion-row', style: 'display:flex;gap:8px;margin-bottom:6px' }, [
      keySelect,
      valueInput,
      el('button', {
        class: 'btn tiny',
        type: 'button',
        text: '×',
        'aria-label': '移除这条情感映射',
        title: '移除这条情感映射',
        onclick: () => row.remove(),
      }),
    ])
    node.append(row)
  }
  for (const [key, value] of Object.entries(styles)) addRow(key, value)
  const addButton = el('button', {
    class: 'btn tiny', type: 'button', text: '+ 添加情感',
    onclick: () => addRow(),
  })
  const wrap = el('div', {}, [node, addButton])
  const read = () => {
    const out = {}
    for (const row of node.querySelectorAll('.emotion-row')) {
      const key = row.querySelector('select[name="emotionKey"]')?.value
      const value = row.querySelector('input[name="emotionValue"]')?.value.trim()
      if (key && value) out[key] = value
    }
    return out
  }
  return { node: wrap, read }
}

async function newVoice() {
  const tts = providersOf('tts')
  if (!tts.length) {
    toast('先在上方加一个语音合成供应商')
    return
  }
  const providerSelect = select('providerId', tts.map((item) => [item.id, `${item.name}${item.usable ? '' : '（不可用）'}`]), tts[0].id)
  const voiceSelect = select('voice', [['', '加载中…']], '')
  const nameInput = input('name', '')
  const rateInput = input('rate', '', { placeholder: '例如 +0% 或留空' })

  const loadVoices = async () => {
    voiceSelect.replaceChildren(el('option', { value: '', text: '加载中…' }))
    try {
      const payload = await api(`/admin/api/providers/${encodeURIComponent(providerSelect.value)}/voices`)
      voiceSelect.replaceChildren()
      const list = payload.voices || []
      for (const voice of preferMandarin(list)) {
        voiceSelect.append(el('option', { value: voice.id, text: `${voice.name}${voice.lang ? ` · ${voice.lang}` : ''}` }))
      }
      if (!list.length) voiceSelect.append(el('option', { value: '', text: '这个供应商没有可用音色' }))
    } catch (error) {
      voiceSelect.replaceChildren(el('option', { value: '', text: error.message }))
    }
  }

  providerSelect.addEventListener('change', loadVoices)

  const emotions = emotionStylesEditor()
  const body = el('div', {}, [
    field('名称', nameInput),
    field('语音供应商', providerSelect),
    field('音色', voiceSelect),
    field('语速', rateInput, 'SAPI 是 -10..10 的整数；Edge 是 +0% 这种百分比。'),
    field('情感风格（A6）', emotions.node,
      '情感词 → 厂商 style。Edge/SAPI 无情感控制，可不填；支持情感的引擎按厂商文档填。'),
  ])
  openModal('新音色', body, async () => {
    const values = formValues(body)
    if (!values.name) throw new Error('请填名称')
    values.emotion = { styles: emotions.read() }
    await api('/admin/api/voices', { method: 'POST', body: JSON.stringify(values) })
    await refresh()
    toast('音色已创建')
  })
  loadVoices()
}

function editVoice(voice) {
  const tts = providersOf('tts')
  const providerSelect = select('providerId', tts.map((item) => [item.id, `${item.name}${item.usable ? '' : '（不可用）'}`]), voice.providerId)
  const nameInput = input('name', voice.name || '')
  const voiceInput = input('voice', voice.voice || '', { placeholder: '供应商音色 id' })
  const rateInput = input('rate', voice.rate || '', { placeholder: '例如 +0% 或留空' })
  const emotions = emotionStylesEditor(voice.emotion?.styles || {})
  const body = el('div', {}, [
    field('名称', nameInput),
    field('语音供应商', providerSelect),
    field('音色', voiceInput, '供应商的音色 id，如 zh-CN-XiaoxiaoNeural。'),
    field('语速', rateInput, 'SAPI 是 -10..10 的整数；Edge 是 +0% 这种百分比。'),
    field('情感风格（A6）', emotions.node,
      '情感词 → 厂商 style。Edge/SAPI 无情感控制，可不填。'),
  ])
  openModal(`编辑 ${voice.name}`, body, async () => {
    const values = formValues(body)
    if (!values.name) throw new Error('请填名称')
    values.emotion = { styles: emotions.read() }
    await api(`/admin/api/voices/${voice.id}`, { method: 'PATCH', body: JSON.stringify(values) })
    await refresh()
    toast('已保存')
  })
}

async function previewVoice(voice) {
  const stage = data.stages[0]?.id || 'default'
  try {
    await api(`/v1/stage/${stage}/utterances`, {
      method: 'POST',
      body: JSON.stringify({ text: '你好，这是音色试听。', voiceId: voice.id }),
    })
    toast('已发送试听')
  } catch (error) {
    toast(error.message)
  }
}

async function removeVoice(voice) {
  if (!confirm(`删除音色「${voice.name}」？`)) return
  await api(`/admin/api/voices/${voice.id}`, { method: 'DELETE' })
  await refresh()
  toast('已删除')
}

export { editVoice, emotionStyleCount, emotionStylesEditor, newVoice, previewVoice, removeVoice, voiceSection }
