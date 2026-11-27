/* 供应商测试台：面板长什么样，完全由 vendor.test 决定。

   这里没有一处 `if (vendor === 'xxx')`。厂商声明了 speed 就出语速滑块，声明了
   enum 就出下拉，声明了 voices 就去拉音色列表。加一家供应商只要在后端登记
   TestSchema，这个面板自动跟着变。 */

import { api, el, pill, toast } from './core.js'
import { preferMandarin } from './lookups.js'
import { field, select } from './modal.js'
import { vendorOf } from './providers.js'

const UNIT_SUFFIX = {
  ratio: '×',
  percent: '%',
  percent0to100: '',
  volume50: '',
  hz: 'Hz',
  semitone: '半音',
  sapi: '档',
  float: '',
  int: '',
}

/* 一张厂商卡片可能装多个模型族（百炼有四族），各族的参数并不相同。
   后端会按记录下发裁剪过的 test；没有时退回厂商默认表。 */
function schemaOf(record, vendor) {
  return record?.test || vendor?.test || {}
}

function paramControl(param) {
  if (param.unit === 'enum') {
    const node = select(param.key, param.options || [], param.options?.[0]?.[0] ?? '')
    return { node, read: () => node.value }
  }
  const value = el('span', { class: 'pt-value' })
  const slider = el('input', {
    type: 'range',
    name: param.key,
    min: String(param.min),
    max: String(param.max),
    step: String(param.step),
    value: String(param.default),
    class: 'param-slider',
  })
  const show = () => {
    const suffix = UNIT_SUFFIX[param.unit] ?? ''
    value.textContent = `${slider.value}${suffix ? ` ${suffix}` : ''}`
  }
  slider.addEventListener('input', show)
  show()
  const reset = el('button', {
    class: 'param-reset',
    type: 'button',
    text: '↺',
    title: '回到默认',
    onclick: () => {
      slider.value = String(param.default)
      show()
    },
  })
  const node = el('div', { class: 'pt-slider' }, [slider, value, reset])
  return { node, read: () => Number(slider.value) }
}

/** Renders every declared knob. Returns the host plus a reader for the payload. */
function paramPanel(schema) {
  const host = el('div', { class: 'pt-params' })
  const readers = {}
  for (const param of schema?.params || []) {
    const control = paramControl(param)
    readers[param.key] = control.read
    host.append(field(param.label, control.node, param.hint))
  }
  const read = () => {
    const out = {}
    for (const [key, reader] of Object.entries(readers)) out[key] = reader()
    return out
  }
  return { node: host, read, empty: Object.keys(readers).length === 0 }
}

/** Voice dropdown backed by the provider's own list, refreshed on demand. */
function voicePicker(record) {
  const node = select('voice', [['', '加载中…']], '')
  // 复刻 / 设计音色不在系统音色表里（百炼 v3.5 就没有系统音色），
  // 所以给一个手填框：选了「手填」就以输入框的 id 为准。
  const custom = el('input', {
    type: 'text',
    placeholder: '手填音色 id（复刻 / 设计音色），留空用下拉选择',
  })
  custom.classList.add('hidden')
  const reload = async () => {
    node.replaceChildren(el('option', { value: '', text: '加载中…' }))
    try {
      const payload = await api(`/admin/api/providers/${encodeURIComponent(record.id)}/voices`)
      node.replaceChildren()
      const list = payload.voices || []
      if (!list.length) {
        node.append(el('option', { value: '', text: '没有系统音色，请在下面手填 id' }))
        custom.classList.remove('hidden')
        return
      }
      node.append(el('option', { value: '', text: '（手填下面）' }))
      const choices = preferMandarin(list)
      for (const voice of choices) {
        node.append(el('option', {
          value: voice.id,
          text: `${voice.name}${voice.lang ? ` · ${voice.lang}` : ''}`,
        }))
      }
      // 默认落到第一个系统音色：留空会让厂商自己挑一个，试听时听到的
      // 就不是下拉里显示的那个了。
      if (choices.length) node.value = choices[0].id
    } catch (error) {
      node.replaceChildren(el('option', { value: '', text: error.message }))
      custom.classList.remove('hidden')
    }
  }
  node.addEventListener('change', () => {
    custom.classList.toggle('hidden', Boolean(node.value))
  })
  reload()
  const read = () => custom.value.trim() || node.value
  return { node: el('div', {}, [node, custom]), reload, read }
}

function benchHead(record, vendor, title) {
  return el('div', { class: 'pt-head' }, [
    el('strong', { text: title }),
    pill(record.name || vendor?.label || record.id),
    pill(record.usable ? '可用' : '不可用', record.usable ? 'ok' : 'bad'),
  ])
}

/** TTS bench: text + this vendor's real knobs + an audio player. */
function synthBench(record) {
  const vendor = vendorOf(record)
  const schema = schemaOf(record, vendor)
  const params = paramPanel(schema)
  const picker = schema.voices ? voicePicker(record) : null
  const text = el('textarea', {
    name: 'text',
    rows: '3',
    placeholder: '要合成的文本，例如：你好小哈。',
  })
  text.value = '你好，这是一次语音合成测试。'
  const status = el('span', { class: 'hint' })
  const player = el('audio', { controls: 'controls', class: 'pt-audio' })
  const run = el('button', { class: 'btn primary', text: '合成试听' })

  run.onclick = async () => {
    const value = text.value.trim()
    if (!value) {
      toast('先写点要合成的文本')
      return
    }
    run.disabled = true
    status.textContent = '合成中…'
    try {
      const result = await api(`/admin/api/providers/${encodeURIComponent(record.id)}/synth`, {
        method: 'POST',
        body: JSON.stringify({ text: value, voice: picker?.read() || null, params: params.read() }),
      })
      player.src = `${result.url}?t=${Date.now()}`
      player.classList.remove('hidden')
      status.textContent = `时长 ${result.duration}s · 采样 ${result.sampleRate}Hz · 耗时 ${result.elapsed}s`
      player.play().catch(() => {})
    } catch (error) {
      status.textContent = error.message
    } finally {
      run.disabled = false
    }
  }

  const controls = el('div', {}, [
    field('文本', text),
    picker ? field('音色', picker.node) : null,
    params.empty ? el('p', { class: 'hint', text: '这家没有可调参数。' }) : params.node,
    el('div', { class: 'card-actions' }, [run, status]),
  ])
  player.classList.add('hidden')
  return el('div', { class: 'pt-bench' }, [
    benchHead(record, vendor, '语音合成测试'),
    schema.hint ? el('p', { class: 'hint', text: schema.hint }) : null,
    controls,
    player,
  ])
}

/** ASR bench: upload a file, pick the knobs this vendor accepts, read the text. */
function transcribeBench(record) {
  const vendor = vendorOf(record)
  const schema = schemaOf(record, vendor)
  const params = paramPanel(schema)
  const file = el('input', { type: 'file', name: 'file', accept: 'audio/*,.wav,.mp3,.m4a,.opus,.webm' })
  const hotwords = el('input', { name: 'hotwords', placeholder: '逗号分隔，例如：数字人, 唤醒词' })
  const context = el('textarea', { name: 'context', rows: '2', placeholder: '可选：给识别一段前置上下文' })
  const status = el('span', { class: 'hint' })
  const output = el('div', { class: 'pt-output', text: '还没有识别结果。' })
  const run = el('button', { class: 'btn primary', text: '开始识别' })

  run.onclick = async () => {
    const chosen = file.files?.[0]
    if (!chosen) {
      toast('先选一个音频文件')
      return
    }
    run.disabled = true
    status.textContent = '识别中…'
    const query = new URLSearchParams()
    const values = params.read()
    if (values.language) query.set('language', values.language)
    if (schema.hotwords && hotwords.value.trim()) query.set('hotwords', hotwords.value.trim())
    if (schema.context && context.value.trim()) query.set('context', context.value.trim())
    const body = new FormData()
    body.append('file', chosen)
    try {
      const response = await fetch(
        `/admin/api/providers/${encodeURIComponent(record.id)}/transcribe?${query}`,
        { method: 'POST', body },
      )
      const payload = await response.json()
      if (!response.ok) throw new Error(payload.detail || '识别失败')
      output.replaceChildren(
        el('div', { class: 'pt-text', text: payload.text || '（没有文本）' }),
        el('div', { class: 'hint', text: `语种 ${payload.language || '未报告'} · 音频 ${payload.duration ?? '—'}s · 耗时 ${payload.elapsed}s` }),
      )
      status.textContent = '完成'
    } catch (error) {
      status.textContent = error.message
      output.textContent = error.message
    } finally {
      run.disabled = false
    }
  }

  return el('div', { class: 'pt-bench' }, [
    benchHead(record, vendor, '语音识别测试'),
    schema.hint ? el('p', { class: 'hint', text: schema.hint }) : null,
    field('音频文件', file, 'wav / mp3 / m4a / opus / webm，25MB 以内。'),
    params.empty ? null : params.node,
    schema.hotwords ? field('热词', hotwords, '提升专名命中率，逗号分隔。') : null,
    schema.context ? field('上下文', context) : null,
    el('div', { class: 'card-actions' }, [run, status]),
    output,
  ])
}

/** LLM bench: a real conversation, streamed straight from the vendor. */
function chatBench(record) {
  const vendor = vendorOf(record)
  const schema = schemaOf(record, vendor)
  const params = paramPanel(schema)
  const system = el('textarea', { name: 'system', rows: '2', placeholder: '可选：system 提示词' })
  const draft = el('textarea', { name: 'draft', rows: '2', placeholder: '说点什么，Enter 发送、Shift+Enter 换行' })
  const log = el('div', { class: 'pt-chat' })
  const status = el('span', { class: 'hint' })
  const send = el('button', { class: 'btn primary', text: '发送' })
  const clear = el('button', { class: 'btn', text: '清空对话' })
  const history = []
  let streaming = null

  const bubble = (role, text) => {
    const node = el('div', { class: `pt-bubble ${role}` }, [
      el('span', { class: 'pt-role', text: role === 'user' ? '我' : '模型' }),
      el('span', { class: 'pt-body', text }),
    ])
    log.append(node)
    log.scrollTop = log.scrollHeight
    return node.querySelector('.pt-body')
  }

  const stop = () => {
    if (streaming) {
      streaming.abort()
      streaming = null
    }
    send.disabled = false
  }

  const submit = async () => {
    const value = draft.value.trim()
    if (!value) return
    draft.value = ''
    history.push({ role: 'user', content: value })
    bubble('user', value)
    const body = bubble('assistant', '…')
    send.disabled = true
    status.textContent = '生成中…'
    const controller = new AbortController()
    streaming = controller
    let answer = ''
    try {
      const response = await fetch(`/admin/api/providers/${encodeURIComponent(record.id)}/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          messages: history,
          system: system.value.trim() || null,
          params: params.read(),
        }),
        signal: controller.signal,
      })
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}))
        throw new Error(payload.detail || '对话失败')
      }
      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      for (;;) {
        const { done, value: chunk } = await reader.read()
        if (done) break
        buffer += decoder.decode(chunk, { stream: true })
        const blocks = buffer.split('\n\n')
        buffer = blocks.pop() || ''
        for (const block of blocks) {
          const line = block.split('\n').find((item) => item.startsWith('data: '))
          if (!line) continue
          const event = JSON.parse(line.slice(6))
          if (event.type === 'delta') {
            answer += event.text
            body.textContent = answer
            log.scrollTop = log.scrollHeight
          } else if (event.type === 'error') {
            throw new Error(event.message)
          } else if (event.type === 'end') {
            status.textContent = `完成 · ${event.pieces} 段 · ${event.elapsed}s`
          }
        }
      }
      if (answer) history.push({ role: 'assistant', content: answer })
      else body.textContent = '（没有回复）'
    } catch (error) {
      if (error.name === 'AbortError') {
        status.textContent = '已停止'
        body.textContent = answer || '（已停止）'
      } else {
        status.textContent = error.message
        body.textContent = error.message
      }
    } finally {
      streaming = null
      send.disabled = false
    }
  }

  send.onclick = submit
  draft.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      submit()
    }
  })
  clear.onclick = () => {
    stop()
    history.length = 0
    log.replaceChildren()
    status.textContent = ''
  }

  return el('div', { class: 'pt-bench' }, [
    benchHead(record, vendor, '大模型对话测试'),
    schema.hint ? el('p', { class: 'hint', text: schema.hint }) : null,
    field('System', system),
    params.empty ? null : params.node,
    log,
    field('输入', draft),
    el('div', { class: 'card-actions' }, [
      send,
      el('button', { class: 'btn', text: '停止', onclick: stop }),
      clear,
      status,
    ]),
  ])
}

const BENCHES = { asr: transcribeBench, tts: synthBench, llm: chatBench }

function benchFor(record) {
  const build = BENCHES[record.kind]
  return build ? build(record) : null
}

export { benchFor, chatBench, paramPanel, synthBench, transcribeBench, voicePicker }
