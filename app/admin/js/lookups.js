/* Id -> record lookups over the current overview payload. */

import { data } from './state.js'
function modelById(id) {
  return (data?.models || []).find((item) => item.id === id)
}

function voiceById(id) {
  return (data?.voices || []).find((item) => item.id === id)
}

function providersOf(kind) {
  return (data?.providers || []).filter((item) => item.kind === kind)
}

function providerById(id) {
  return (data?.providers || []).find((item) => item.id === id)
}

/** Put a mainland Mandarin voice first.

   Edge lists every locale it has, so the raw first entry is Afrikaans and the
   first `zh` is Cantonese. Neither reads a simplified-Chinese test line well. */
function preferMandarin(list) {
  const items = list || []
  const locale = (voice) => String(voice.lang || voice.id || '')
  const chosen =
    items.find((voice) => /^zh-CN/i.test(locale(voice))) ||
    items.find((voice) => /^zh/i.test(locale(voice)))
  return chosen ? [chosen, ...items.filter((voice) => voice !== chosen)] : items
}

export { modelById, preferMandarin, providerById, providersOf, voiceById }
