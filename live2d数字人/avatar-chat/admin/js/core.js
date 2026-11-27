/* DOM helpers, inline icons, and the decorate() pass that injects them. */

import { currentView } from './state.js'
const $ = (id) => document.getElementById(id)

function toast(message) {
  const node = $('toast')
  node.textContent = message
  node.classList.add('show')
  clearTimeout(toast.timer)
  toast.timer = setTimeout(() => node.classList.remove('show'), 1800)
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  const text = await response.text()
  const payload = text ? JSON.parse(text) : null
  if (!response.ok) {
    const detail = payload?.detail
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail || payload))
  }
  return payload
}

function el(tag, props = {}, children = []) {
  const node = document.createElement(tag)
  // Every button built by a view is an action button; without an explicit
  // type the HTML default is "submit", which is a trap the moment a view is
  // ever wrapped in a <form>. Set it once here instead of at 80 call sites.
  if (tag === 'button') node.type = 'button'
  for (const [key, value] of Object.entries(props)) {
    if (key === 'class') node.className = value
    else if (key === 'text') node.textContent = value
    else if (key === 'html') node.innerHTML = value
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value)
    else if (value !== null && value !== undefined) node.setAttribute(key, value)
  }
  for (const child of [].concat(children)) {
    if (child) node.append(child)
  }
  return node
}

function pill(text, tone = '') {
  return el('span', { class: `pill ${tone}`.trim(), text })
}

/* Inline stroke icons (24×24, round caps): the reference rail is icon-led, so
   nav, buttons, card heads, stat tiles, section titles and empty states all
   carry one. Only paths live here; icon() supplies the stroke settings. */

const ICON_PATHS = {
  stages: "<rect x='3' y='4' width='18' height='13' rx='2.5'/><path d='M12 17v4M8 21h8'/><path d='m10.5 8 4 2.5-4 2.5z'/>",
  models: "<path d='M12 3l8 4.5v9L12 21l-8-4.5v-9z'/><path d='M12 12l8-4.5M12 12v9M12 12L4 7.5'/>",
  providers: "<rect x='3' y='4' width='18' height='7' rx='2'/><rect x='3' y='13' width='18' height='7' rx='2'/><path d='M7 7.5h.01M7 16.5h.01'/>",
  asr: "<rect x='9' y='3' width='6' height='11' rx='3'/><path d='M5 11a7 7 0 0 0 14 0M12 18v3'/><path d='M3 20h4M17 20h4'/>",
  tts: "<path d='M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4'/>",
  llm: "<path d='m12 3 2.2 5.6L20 11l-5.8 2.4L12 19l-2.2-5.6L4 11l5.8-2.4z'/><path d='M18.5 3.5v3M17 5h3'/>",
  voices: "<path d='M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4'/>",
  knowledge: "<path d='M2 4h6a4 4 0 0 1 4 4v12a3 3 0 0 0-3-3H2z'/><path d='M22 4h-6a4 4 0 0 0-4 4v12a3 3 0 0 1 3-3h7z'/>",
  rules: "<path d='M13 2 3 14h9l-1 8 10-12h-9z'/>",
  glossary: "<path d='M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z'/><path d='M7.5 7.5h.01'/>",
  speakers: "<rect x='9' y='3' width='6' height='11' rx='3'/><path d='M5 11a7 7 0 0 0 14 0M12 18v3'/>",
  motionlab: "<path d='M5 9l-3 3 3 3M9 5l3-3 3 3M15 19l-3 3-3-3M19 9l3 3-3 3M2 12h20M12 2v20'/>",
  params: "<path d='M3 6h9M17 6h4M3 12h3M11 12h10M3 18h11M19 18h2'/><circle cx='14.5' cy='6' r='2.5'/><circle cx='8.5' cy='12' r='2.5'/><circle cx='16.5' cy='18' r='2.5'/>",
  console: "<rect x='3' y='4' width='18' height='16' rx='2.5'/><path d='m7 9 3 3-3 3M13 15h4'/>",
  plus: "<path d='M12 5v14M5 12h14'/>",
  upload: "<path d='M12 16V4M7 9l5-5 5 5M4 20h16'/>",
  refresh: "<path d='M20.5 12a8.5 8.5 0 1 1-2.6-6.1M20.5 3.5v5h-5'/>",
  edit: "<path d='M4 20l1-4L16.5 4.5a2.1 2.1 0 0 1 3 3L8 19z'/><path d='m13.5 6.5 3 3'/>",
  trash: "<path d='M4 7h16M9 7V5a1.5 1.5 0 0 1 1.5-1.5h3A1.5 1.5 0 0 1 15 5v2M6.5 7l1 13h9l1-13M10 11v6M14 11v6'/>",
  external: "<path d='M15 4h5v5M20 4 11 13M18 14v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h5'/>",
  check: "<path d='m5 12.5 4.5 4.5L19 7'/>",
  x: "<path d='M6 6l12 12M18 6L6 18'/>",
  search: "<circle cx='11' cy='11' r='6.5'/><path d='m16 16 4.5 4.5'/>",
  send: "<path d='M21 3 10.5 13.5M21 3l-7 18-3.5-7.5L3 10z'/>",
  stop: "<rect x='6' y='6' width='12' height='12' rx='2.5'/>",
  eraser: "<path d='M7 20h13M6.5 19.5l-3-3a2 2 0 0 1 0-2.8l9-9a2 2 0 0 1 2.8 0l5 5a2 2 0 0 1 0 2.8l-7 7a2 2 0 0 1-2.8 0z'/>",
  volume: "<path d='M4 9v6h4l5 4V5L8 9z'/><path d='M16.5 8.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12'/>",
  activity: "<path d='M3 12h4l3-8 4 16 3-8h4'/>",
  spark: "<path d='m12 3 2.2 5.6L20 11l-5.8 2.4L12 19l-2.2-5.6L4 11l5.8-2.4z'/><path d='M18.5 3.5v3M17 5h3'/>",
  link: "<path d='M9.5 14.5 14.5 9.5M8 11l-2.5 2.5a3.5 3.5 0 0 0 5 5L13 16M16 13l2.5-2.5a3.5 3.5 0 0 0-5-5L11 8'/>",
  tag: "<path d='M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z'/><path d='M7.5 7.5h.01'/>",
  frame: "<path d='M6 2v14a2 2 0 0 0 2 2h14M2 6h14a2 2 0 0 1 2 2v14'/>",
  smile: "<circle cx='12' cy='12' r='9'/><path d='M8.5 14a4.5 4.5 0 0 0 7 0M9 9.5h.01M15 9.5h.01'/>",
  mic: "<rect x='9' y='3' width='6' height='11' rx='3'/><path d='M5 11a7 7 0 0 0 14 0M12 18v3'/>",
  bell: "<path d='M6 9a6 6 0 0 1 12 0c0 5 2 6 2 6H4s2-1 2-6M10 19a2.2 2.2 0 0 0 4 0'/>",
  scissors: "<circle cx='6' cy='6' r='2.5'/><circle cx='6' cy='18' r='2.5'/><path d='M8 7.5 20 18M8 16.5 20 6'/>",
  message: "<path d='M21 11.5a8.5 8.5 0 0 1-8.5 8.5c-1.6 0-3.1-.4-4.4-1.2L3 20l1.2-5.1A8.5 8.5 0 1 1 21 11.5z'/>",
  heart: "<path d='M12 20s-7.5-4.7-9.3-9A5.2 5.2 0 0 1 12 6.6 5.2 5.2 0 0 1 21.3 11c-1.8 4.3-9.3 9-9.3 9z'/>",
  users: "<circle cx='9' cy='8' r='3.5'/><path d='M2.5 20a6.5 6.5 0 0 1 13 0M16 4.6a3.5 3.5 0 0 1 0 6.8M17.5 13.6a6.5 6.5 0 0 1 4 6.4'/>",
  globe: "<circle cx='12' cy='12' r='9'/><path d='M3 12h18M12 3a13.5 13.5 0 0 1 0 18 13.5 13.5 0 0 1 0-18z'/>",
  files: "<path d='M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z'/><path d='M14 3v5h5M9 13h6M9 17h4'/>",
  eye: "<path d='M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z'/><circle cx='12' cy='12' r='3'/>",
  layers: "<path d='m12 2.5 9 5-9 5-9-5z'/><path d='m3 12.5 9 5 9-5M3 17l9 5 9-5'/>",
  type: "<path d='M5 6V4h14v2M12 4v16M9 20h6'/>",
  inbox: "<path d='M5 4h14l2 9v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-5z'/><path d='M3 13h5l2 3h4l2-3h5'/>",
  moon: "<path d='M20 13.5A8.5 8.5 0 1 1 10.5 4a7 7 0 0 0 9.5 9.5z'/>",
  info: "<circle cx='12' cy='12' r='9'/><path d='M12 11v5M12 8h.01'/>",
  sparkle: "<path d='M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z'/>",
  life: "<path d='M12 20s-7.5-4.7-9.3-9A5.2 5.2 0 0 1 12 6.6 5.2 5.2 0 0 1 21.3 11c-1.8 4.3-9.3 9-9.3 9z'/><path d='M7.5 12h2l1.2-2.2 1.6 4.4 1.2-2.2h3'/>",
  image: "<rect x='3' y='4' width='18' height='16' rx='2.5'/><circle cx='9' cy='10' r='1.8'/><path d='m4.5 18 5-5 3.5 3.5 3-3 3.5 3.5'/>",
  palette: "<path d='M12 21a9 9 0 1 1 9-9c0 2.5-2 3.2-3.6 3.2H16a2 2 0 0 0-1.4 3.4c.5.6.2 1.6-.6 1.9-.6.3-1.3.5-2 .5z'/><circle cx='7.6' cy='12' r='1.1'/><circle cx='10' cy='8' r='1.1'/><circle cx='14.6' cy='7.6' r='1.1'/>",
  sliders: "<path d='M4 7h7M15 7h5M4 17h5M13 17h7'/><circle cx='13' cy='7' r='2.2'/><circle cx='11' cy='17' r='2.2'/>",
}

function icon(name, cls = 'ico') {
  const span = document.createElement('span')
  span.className = cls
  span.setAttribute('aria-hidden', 'true')
  span.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${ICON_PATHS[name] || ICON_PATHS.sparkle}</svg>`
  return span
}

/* Button labels double as the icon key: leading glyphs (+ ↑ ↻ ×) are replaced
   by real icons, the rest matched by label. Render call sites stay icon-free. */

const BUTTON_ICONS = [
  [/^\+/, 'plus'], [/^↑/, 'upload'], [/^↻/, 'refresh'], [/^×$/, 'x'],
  [/^取消$/, 'x'], [/^保存$/, 'check'], [/^编辑/, 'edit'], [/^删除/, 'trash'],
  [/^打开舞台/, 'external'], [/^发送$/, 'send'], [/^打断$/, 'stop'],
  [/^清空队列$/, 'eraser'], [/^刷新状态$/, 'refresh'], [/^试听$/, 'volume'],
  [/^测试$/, 'activity'], [/^映射$/, 'link'], [/^动作名$/, 'tag'], [/^构图$/, 'frame'],
  [/^检索测试$/, 'search'], [/^回到默认待机$/, 'moon'], [/^重置表情$/, 'smile'],
  [/^合成试听$/, 'volume'], [/^开始识别$/, 'mic'], [/^停止$/, 'stop'],
  [/^清空对话$/, 'eraser'], [/^识别台$/, 'mic'], [/^合成台$/, 'volume'], [/^对话台$/, 'message'],
  [/^注册声纹/, 'mic'], [/^上传/, 'upload'], [/^粘贴/, 'plus'], [/^新/, 'plus'],
]

const SECTION_ICONS = [
  ['语音输入', 'mic'], ['语音唤醒', 'bell'], ['断句', 'scissors'], ['垫场响应', 'message'],
  ['情绪感知', 'heart'], ['说话人区分', 'users'], ['多语翻译', 'globe'],
  ['资料列表', 'files'], ['手动注视', 'eye'], ['动作', 'motionlab'], ['表情', 'smile'],
  ['业务词', 'link'], ['事件流', 'activity'], ['当前状态', 'info'],
  ['语音识别供应商', 'asr'], ['语音合成供应商', 'tts'], ['大模型供应商', 'llm'],
  ['语音识别测试', 'mic'], ['语音合成测试', 'volume'], ['大模型对话测试', 'message'],
  ['识别测试', 'mic'], ['对话测试', 'message'], ['音色', 'voices'],
  ['语音识别', 'mic'], ['语音合成', 'volume'], ['大模型', 'sparkle'],
]

const STAT_ICONS = { 资料: 'files', 分段: 'layers', 字数: 'type' }

/** Idempotent icon pass over rendered markup. The MutationObserver at boot
 *  re-runs it whenever a view, modal or list replaces its children, so no
 *  render function needs to know about icons. */

function decorate() {
  for (const button of document.querySelectorAll('.nav-item')) {
    if (!button.querySelector(':scope > .ico')) button.prepend(icon(button.dataset.view))
  }
  for (const head of document.querySelectorAll('.nav-group-head')) {
    if (!head.querySelector(':scope > .ico')) {
      head.prepend(icon(head.closest('.nav-group')?.dataset.icon || 'sparkle'))
    }
  }
  for (const node of document.querySelectorAll('button.btn, a.btn, a.stage-link')) {
    if (node.querySelector(':scope > .ico')) continue
    const label = node.textContent.trim()
    const rule = BUTTON_ICONS.find(([pattern]) => pattern.test(label))
    if (!rule) continue
    const text = label.replace(/^[+↑↻]\s*/, '').replace(/\s*↗$/, '')
    node.textContent = text
    if (!text) node.classList.add('icon-only')
    node.prepend(icon(rule[1]))
  }
  for (const head of document.querySelectorAll('.card-head')) {
    if (!head.querySelector(':scope > .chip')) head.prepend(icon(currentView, 'chip'))
  }
  for (const stat of document.querySelectorAll('.stat')) {
    if (stat.querySelector(':scope > .chip')) continue
    const label = stat.querySelector('.stat-label')?.textContent || ''
    stat.append(icon(STAT_ICONS[label] || 'sparkle', 'chip chip-dark'))
  }
  for (const title of document.querySelectorAll('.section-title, .form-section, .console-grid h3')) {
    if (title.querySelector(':scope > .ico')) continue
    const text = title.textContent.trim()
    const rule = SECTION_ICONS.find(([prefix]) => text.startsWith(prefix))
    title.prepend(icon(rule ? rule[1] : 'sparkle'))
  }
  for (const empty of document.querySelectorAll('.empty')) {
    if (!empty.querySelector(':scope > .ico')) empty.prepend(icon('inbox'))
  }
  for (const bar of document.querySelectorAll('.search-bar, .param-toolbar')) {
    if (!bar.querySelector(':scope > .ico')) bar.prepend(icon('search'))
  }
  for (const table of document.querySelectorAll('table.table')) {
    if (table.parentElement?.classList.contains('table-wrap')) continue
    const wrap = el('div', { class: 'table-wrap' })
    table.replaceWith(wrap)
    wrap.append(table)
  }
  for (const input of document.querySelectorAll('input[type="file"]')) {
    upgradeFileInput(input)
  }
}

/* A native file input prints the OS language ("Choose File / No file chosen")
   in the middle of an otherwise Chinese sheet. Swap the chrome for a real
   button and a filename readout; the input stays in the DOM — only hidden — so
   every `input.files` read and FormData append keeps working unchanged. */
function upgradeFileInput(input) {
  if (input.dataset.prettyFile === 'on') return
  // The background drawer ships its own picker pair (and its own IndexedDB
  // handling); wrapping those again would nest two "选择文件" buttons.
  if (input.closest('[data-bg-panel]')) return
  input.dataset.prettyFile = 'on'
  input.classList.add('visually-hidden')
  input.tabIndex = -1

  const name = el('span', { class: 'file-pick-name', text: '未选择文件' })
  const pick = el('button', {
    class: 'btn tiny',
    type: 'button',
    text: '选择文件',
    onclick: () => input.click(),
  })
  const wrap = el('div', { class: 'file-pick' }, [pick, name])
  input.after(wrap)
  wrap.append(input)

  input.addEventListener('change', () => {
    const file = input.files?.[0]
    name.textContent = file ? file.name : '未选择文件'
    name.classList.toggle('has-file', Boolean(file))
  })
  input.addEventListener('focus', () => pick.focus())
}

export { $, BUTTON_ICONS, ICON_PATHS, SECTION_ICONS, STAT_ICONS, api, decorate, el, icon, pill, toast }
