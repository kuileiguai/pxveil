/* 大模型子页：这一类的供应商卡片 + 一个直连厂商的流式对话台。 */

import { $, el } from './core.js'
import { benchFor } from './provider-test.js'
import { providerGrid } from './providers.js'
import { providersOf } from './lookups.js'

let llmBenchId = null

function renderLlm() {
  const host = $('view-llm')
  if (!host) return
  host.replaceChildren()
  const records = providersOf('llm')
  if (!llmBenchId || !records.some((item) => item.id === llmBenchId)) {
    llmBenchId = records.find((item) => item.usable)?.id || records[0]?.id || null
  }

  host.append(el('h3', { class: 'section-title', text: '大模型供应商' }))
  host.append(providerGrid('llm', (record) => [
    el('button', {
      class: `btn tiny${record.id === llmBenchId ? ' is-selected' : ''}`,
      text: '对话台',
      type: 'button',
      'aria-pressed': String(record.id === llmBenchId),
      onclick: () => {
        llmBenchId = record.id
        renderLlm()
      },
    }),
  ]))

  const current = records.find((item) => item.id === llmBenchId)
  if (current) {
    host.append(el('h3', { class: 'section-title', text: '对话测试' }))
    host.append(benchFor(current))
  }
  host.append(el('p', { class: 'hint', style: 'margin-top:16px' }, [
    '对话台直连厂商接口，不经过舞台人设、知识库与互动规则——用来判断这家模型本身通不通。',
    el('br'),
    '要验证完整业务回复，去「工具 → 调试台」。',
  ]))
}

export { renderLlm }
