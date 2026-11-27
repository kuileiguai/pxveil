/* 语音合成子页：供应商 + 音色 + 合成测试台，三件事在一页里。

   音色属于厂商，所以放在这里而不是单独一页；测试台的参数由厂商自己声明，
   支持语速就出语速，支持情绪就出情绪，不支持就不出现。 */

import { $, el } from './core.js'
import { providersOf } from './lookups.js'
import { benchFor } from './provider-test.js'
import { providerGrid } from './providers.js'
import { newVoice, voiceSection } from './voices.js'

let ttsBenchId = null

function renderTts() {
  const host = $('view-tts')
  if (!host) return
  host.replaceChildren()
  const records = providersOf('tts')
  if (!ttsBenchId || !records.some((item) => item.id === ttsBenchId)) {
    ttsBenchId = records.find((item) => item.usable)?.id || records[0]?.id || null
  }

  host.append(el('h3', { class: 'section-title', text: '语音合成供应商' }))
  host.append(providerGrid('tts', (record) => [
    el('button', {
      class: `btn tiny${record.id === ttsBenchId ? ' is-selected' : ''}`,
      text: '合成台',
      type: 'button',
      'aria-pressed': String(record.id === ttsBenchId),
      onclick: () => {
        ttsBenchId = record.id
        renderTts()
      },
    }),
  ]))

  const current = records.find((item) => item.id === ttsBenchId)
  if (current) {
    host.append(el('h3', { class: 'section-title', text: '语音合成测试' }))
    host.append(benchFor(current))
  }

  host.append(el('h3', { class: 'section-title', text: '音色' }))
  host.append(el('div', { class: 'card-actions', style: 'margin-bottom:12px' }, [
    el('button', { class: 'btn tiny primary', text: '+ 新音色', onclick: newVoice }),
    el('span', { class: 'hint', text: '音色是舞台与训练数据真正引用的东西：换这里，所有舞台一起生效。' }),
  ]))
  host.append(voiceSection())
}

export { renderTts }
