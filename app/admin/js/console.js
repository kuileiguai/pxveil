/* 调试台: send one utterance through the business path and watch events. */

import { $, api, el, toast } from './core.js'
import { EXPRESSION_LABELS } from './labels.js'
import { field, select } from './modal.js'
import { data, eventSource, setEventSource } from './state.js'
function renderConsole() {
  const host = $('view-console')
  host.replaceChildren()
  const stageOptions = (data.stages || []).map((s) => [s.id, s.name || s.id])
  const stageSelect = select('stage', stageOptions, data.stages[0]?.id || 'default')
  const textArea = el('textarea', { name: 'text', rows: '3', placeholder: '要她说的话，可以带 [smile] [nod] 标签' })
  const prioritySelect = select('priority', [['queue', '排队'], ['interrupt', '打断当前']], 'queue')
  const waitInput = el('input', { type: 'checkbox', name: 'wait' })
  const logBox = el('div', { class: 'log' })
  const stateBox = el('div', { class: 'state-box', text: '—' })
  const exprSelect = select('expression', [['', '— 不变 —'], ...Object.keys(EXPRESSION_LABELS).map((k) => [k, `${k}（${EXPRESSION_LABELS[k]}）`])], '')

  const appendLog = (event) => {
    const tone = event.type?.includes('canceled') ? 't-canceled' : event.type?.includes('started') ? 't-started' : event.type?.includes('ended') ? 't-ended' : 't-error'
    logBox.append(el('div', { class: tone, text: `${new Date().toLocaleTimeString()} ${event.type} ${event.text || ''}` }))
    logBox.scrollTop = logBox.scrollHeight
  }

  const refreshState = async () => {
    try {
      stateBox.textContent = JSON.stringify(await api(`/v1/stage/${stageSelect.value}/state`), null, 2)
    } catch (error) {
      stateBox.textContent = error.message
    }
  }

  const connectEvents = () => {
    if (eventSource) eventSource.close()
    setEventSource(new EventSource(`/v1/stage/${stageSelect.value}/events`))
    for (const name of ['utterance.started', 'utterance.ended', 'utterance.canceled']) {
      eventSource.addEventListener(name, (event) => {
        appendLog(JSON.parse(event.data))
        refreshState()
      })
    }
  }

  const send = async () => {
    const payload = {
      text: textArea.value,
      priority: prioritySelect.value,
      expression: exprSelect.value || null,
      wait: waitInput.checked,
    }
    if (!payload.text.trim()) return toast('先写点内容')
    try {
      const result = await api(`/v1/stage/${stageSelect.value}/utterances`, {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      toast(`已发送 ${result.utteranceId}`)
      refreshState()
    } catch (error) {
      toast(error.message)
    }
  }

  const controls = el('div', {}, [
    field('舞台', stageSelect),
    field('台词', textArea),
    field('表情', exprSelect),
    field('优先级', prioritySelect),
    el('label', { class: 'field' }, [
      el('span', {}, [waitInput, el('span', { text: ' 阻塞到说完再返回（测业务同步调用）' })]),
    ]),
    el('div', { class: 'card-actions' }, [
      el('button', { class: 'btn primary', text: '发送', onclick: send }),
      el('button', { class: 'btn', text: '打断', onclick: () => api(`/v1/stage/${stageSelect.value}/interrupt`, { method: 'POST' }).then(refreshState) }),
      el('button', { class: 'btn', text: '清空队列', onclick: () => api(`/v1/stage/${stageSelect.value}/clear`, { method: 'POST' }).then(refreshState) }),
      el('button', { class: 'btn ghost', text: '刷新状态', onclick: refreshState }),
    ]),
  ])

  host.append(el('div', { class: 'console-grid' }, [
    el('div', {}, [controls]),
    el('div', {}, [
      el('h3', { style: 'margin:0 0 8px;font-size:13px', text: '事件流' }),
      logBox,
      el('h3', { style: 'margin:16px 0 8px;font-size:13px', text: '当前状态' }),
      stateBox,
    ]),
  ]))

  stageSelect.addEventListener('change', () => {
    connectEvents()
    refreshState()
  })
  connectEvents()
  refreshState()
}

export { renderConsole }
