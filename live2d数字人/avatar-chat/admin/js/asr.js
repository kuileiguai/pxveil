/* 语音识别子页：这一类的供应商卡片 + 一个上传即测的识别台。 */

import { $, el } from './core.js'
import { benchFor } from './provider-test.js'
import { providerGrid } from './providers.js'
import { providersOf } from './lookups.js'

let asrBenchId = null

function renderAsr() {
  const host = $('view-asr')
  if (!host) return
  host.replaceChildren()
  const records = providersOf('asr')
  if (!asrBenchId || !records.some((item) => item.id === asrBenchId)) {
    asrBenchId = records.find((item) => item.usable)?.id || records[0]?.id || null
  }

  host.append(el('h3', { class: 'section-title', text: '语音识别供应商' }))
  host.append(providerGrid('asr', (record) => [
    el('button', {
      class: `btn tiny${record.id === asrBenchId ? ' is-selected' : ''}`,
      text: '识别台',
      type: 'button',
      'aria-pressed': String(record.id === asrBenchId),
      onclick: () => {
        asrBenchId = record.id
        renderAsr()
      },
    }),
  ]))

  const current = records.find((item) => item.id === asrBenchId)
  if (current) {
    host.append(el('h3', { class: 'section-title', text: '识别测试' }))
    host.append(benchFor(current))
  }
  host.append(el('p', { class: 'hint', style: 'margin-top:16px' }, [
    '舞台在「舞台」页绑定识别供应商；这里只负责配置与验证。',
    el('br'),
    `当前共 ${records.length} 家，可用 ${records.filter((item) => item.usable).length} 家。`,
  ]))
}

export { renderAsr }
