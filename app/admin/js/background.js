/* Background & appearance drawer.

   The console's background is a full-bleed layer behind the glass panels, so
   "changing the background" is just swapping what that layer paints:

     preset → four warm gradients, no files touched
     image  → a local file (kept in IndexedDB) or a URL
     video  → a muted looping file (IndexedDB) or a URL

   Blur and dim are CSS variables owned by the layer, never by the panels — that
   is what keeps the glass readable on top of a busy photo. Everything here is
   per-browser state: no server round-trip, no config file. */

import { $, el, icon, toast } from './core.js'

const STORE_KEY = 'avatar-admin.background'
const DB_NAME = 'avatar-admin-media'
const DB_STORE = 'files'
const MAX_IMAGE_BYTES = 12 * 1024 * 1024
const MAX_VIDEO_BYTES = 120 * 1024 * 1024

const PRESETS = [
  {
    id: 'sand',
    label: '暖砂',
    colors: ['#f7ecdf', '#f0dcc8', '#e4e5e6', '#ccd4da'],
    swatch: 'linear-gradient(150deg,#f8eee2,#eed7c1 55%,#ccd5db)',
  },
  {
    id: 'dusk',
    label: '暮橙',
    colors: ['#fbe4d2', '#f3c6a8', '#e6cfd6', '#c9b9c8'],
    swatch: 'linear-gradient(150deg,#fce7d6,#f1bd9b 52%,#c9b3c6)',
  },
  {
    id: 'mist',
    label: '青雾',
    colors: ['#eaf1f1', '#d8e5e7', '#dce1e8', '#c3ccd8'],
    swatch: 'linear-gradient(150deg,#edf4f4,#d5e3e6 55%,#c1cbd8)',
  },
  {
    id: 'rose',
    label: '烟粉',
    colors: ['#f8e9e6', '#efd3cf', '#e6d8de', '#cdc2cd'],
    swatch: 'linear-gradient(150deg,#faecea,#eecfca 55%,#ccc0cc)',
  },
]

const DEFAULT_STATE = {
  kind: 'preset',
  preset: 'sand',
  blur: 0,
  dim: 0,
  image: null,
  video: null,
}

let state = { ...DEFAULT_STATE }
let imageUrl = null
let videoUrl = null
let previewVideo = null
let lastFocus = null

/* ---------- IndexedDB: the only place a chosen file lives ---------- */

function openDb() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1)
    request.onupgradeneeded = () => {
      const db = request.result
      if (!db.objectStoreNames.contains(DB_STORE)) db.createObjectStore(DB_STORE)
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

async function idbGet(key) {
  try {
    const db = await openDb()
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(DB_STORE, 'readonly')
      const request = tx.objectStore(DB_STORE).get(key)
      request.onsuccess = () => resolve(request.result ?? null)
      request.onerror = () => reject(request.error)
    })
  } catch {
    return null
  }
}

async function idbPut(key, blob) {
  const db = await openDb()
  await new Promise((resolve, reject) => {
    const tx = db.transaction(DB_STORE, 'readwrite')
    tx.objectStore(DB_STORE).put(blob, key)
    tx.oncomplete = () => resolve()
    tx.onerror = () => reject(tx.error)
  })
}

async function idbDelete(key) {
  try {
    const db = await openDb()
    await new Promise((resolve) => {
      const tx = db.transaction(DB_STORE, 'readwrite')
      tx.objectStore(DB_STORE).delete(key)
      tx.oncomplete = () => resolve()
      tx.onerror = () => resolve()
    })
  } catch { /* private mode: nothing to delete */ }
}

/* ---------- persistence ---------- */

function loadState() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE_KEY) || 'null')
    if (!saved || typeof saved !== 'object') return { ...DEFAULT_STATE }
    return {
      ...DEFAULT_STATE,
      kind: ['preset', 'image', 'video'].includes(saved.kind) ? saved.kind : 'preset',
      preset: PRESETS.some((item) => item.id === saved.preset) ? saved.preset : 'sand',
      blur: clamp(Number(saved.blur) || 0, 0, 24),
      dim: clamp(Number(saved.dim) || 0, 0, 70),
      image: saved.image && typeof saved.image === 'object' ? saved.image : null,
      video: saved.video && typeof saved.video === 'object' ? saved.video : null,
    }
  } catch {
    return { ...DEFAULT_STATE }
  }
}

function saveState() {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(state))
  } catch { /* private mode: this session still works, it just forgets */ }
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value))
}

/* ---------- apply to the page ---------- */

function presetById(id) {
  return PRESETS.find((item) => item.id === id) || PRESETS[0]
}

function apply() {
  const root = document.documentElement
  const preset = presetById(state.preset)
  root.style.setProperty('--bg-1', preset.colors[0])
  root.style.setProperty('--bg-2', preset.colors[1])
  root.style.setProperty('--bg-3', preset.colors[2])
  root.style.setProperty('--bg-4', preset.colors[3])
  root.style.setProperty('--bg-blur', `${state.blur}px`)
  root.style.setProperty('--bg-dim-alpha', String(state.dim / 100))

  const layer = $('bg-layer')
  if (layer) layer.dataset.kind = effectiveKind()

  syncMedia()
  syncControls()
}

/* A saved "image" whose blob is gone (cleared site data, failed URL) must not
   leave a blank canvas: fall back to the gradient, which always exists. */
function effectiveKind() {
  if (state.kind === 'image' && !imageUrl) return 'preset'
  if (state.kind === 'video' && !videoUrl) return 'preset'
  return state.kind
}

function syncMedia() {
  const image = $('bg-image')
  const video = $('bg-video')
  if (!image || !video) return

  const kind = effectiveKind()
  image.classList.toggle('is-on', kind === 'image')
  video.classList.toggle('is-on', kind === 'video')
  if (kind !== 'video' && !video.paused) video.pause()
  if (kind === 'video') video.play().catch(() => {})
}

async function hydrateMedia() {
  if (state.image?.store === 'idb') {
    const blob = await idbGet('image')
    if (blob) setImageUrl(URL.createObjectURL(blob))
  } else if (state.image?.url) {
    setImageUrl(state.image.url)
  }

  if (state.video?.store === 'idb') {
    const blob = await idbGet('video')
    if (blob) setVideoUrl(URL.createObjectURL(blob))
  } else if (state.video?.url) {
    setVideoUrl(state.video.url)
  }
  syncMedia()
  syncControls()
  syncPreview()
}

function setImageUrl(url) {
  if (imageUrl && imageUrl.startsWith('blob:')) URL.revokeObjectURL(imageUrl)
  imageUrl = url
  const image = $('bg-image')
  if (image) {
    if (url) image.src = url
    else image.removeAttribute('src')
  }
  syncPreview()
}

/* A broken URL would otherwise leave the layer on the previous background with
   no explanation, so both media elements report failure in plain language. */
function watchMediaErrors() {
  const image = $('bg-image')
  const video = $('bg-video')

  image?.addEventListener('error', () => {
    if (!image.getAttribute('src')) return
    toast('图片打不开：地址失效或服务器不允许跨域')
    state.kind = 'preset'
    saveState()
    apply()
  })

  video?.addEventListener('error', () => {
    if (!video.getAttribute('src')) return
    toast('视频打不开：请用 mp4 / webm，或换成本地文件')
    state.kind = 'preset'
    saveState()
    apply()
  })
}

function setVideoUrl(url) {
  if (videoUrl && videoUrl.startsWith('blob:')) URL.revokeObjectURL(videoUrl)
  videoUrl = url
  const video = $('bg-video')
  if (video) {
    if (url) {
      video.src = url
      video.load()
    } else {
      video.removeAttribute('src')
      video.load()
    }
  }
  syncPreview()
}

/* ---------- preview card ---------- */

function syncPreview() {
  const host = $('bg-preview-media')
  if (!host) return
  if (previewVideo) {
    previewVideo.pause()
    previewVideo.remove()
    previewVideo = null
  }

  const kind = effectiveKind()

  if (kind === 'image') {
    host.style.backgroundImage = `url("${imageUrl}")`
    return
  }

  host.style.backgroundImage = ''

  if (kind === 'video') {
    previewVideo = el('video', {
      muted: 'muted',
      loop: 'loop',
      playsinline: 'playsinline',
      autoplay: 'autoplay',
      'aria-hidden': 'true',
    })
    previewVideo.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;object-fit:cover'
    previewVideo.src = videoUrl
    host.append(previewVideo)
    previewVideo.play().catch(() => {})
    return
  }

  host.style.backgroundImage = presetById(state.preset).swatch
}

/* ---------- controls ---------- */

function syncControls() {
  for (const kind of document.querySelectorAll('.bg-kind')) {
    kind.setAttribute('aria-checked', String(kind.dataset.bgKind === state.kind))
  }
  for (const panel of document.querySelectorAll('[data-bg-panel]')) {
    panel.classList.toggle('hidden', panel.dataset.bgPanel !== state.kind)
  }
  for (const swatch of document.querySelectorAll('.bg-swatch')) {
    swatch.setAttribute('aria-checked', String(swatch.dataset.preset === state.preset))
  }

  const blur = $('bg-blur')
  const dim = $('bg-dim')
  if (blur) blur.value = String(state.blur)
  if (dim) dim.value = String(state.dim)
  const blurValue = $('bg-blur-value')
  const dimValue = $('bg-dim-value')
  if (blurValue) blurValue.textContent = String(state.blur)
  if (dimValue) dimValue.textContent = String(state.dim)

  const status = $('bg-status')
  if (status) {
    const preset = presetById(state.preset)
    if (state.kind === 'image') {
      status.textContent = imageUrl ? `图片 · ${state.image?.name || '已应用'}` : '图片 · 还没选（当前用渐变）'
    } else if (state.kind === 'video') {
      status.textContent = videoUrl ? `视频 · ${state.video?.name || '已应用'}` : '视频 · 还没选（当前用渐变）'
    } else {
      status.textContent = `渐变 · ${preset.label}`
    }
  }

  const imageNote = $('bg-image-note')
  if (imageNote) {
    imageNote.textContent = state.image?.name
      ? `当前：${state.image.name}`
      : '支持 jpg / png / webp / avif。'
  }
  const videoNote = $('bg-video-note')
  if (videoNote) {
    videoNote.textContent = state.video?.name
      ? `当前：${state.video.name}`
      : '静音循环播放；≤ 40 MB 的文件会存进浏览器。'
  }

  // Keep the visible file pickers in step with whatever is already applied,
  // so reopening the drawer doesn't claim "未选择" while a photo is on screen.
  const imageName = $('bg-image-file-name')
  if (imageName) {
    const name = state.image?.name || ''
    imageName.textContent = name || '未选择'
    imageName.classList.toggle('has-file', Boolean(name))
  }
  const videoName = $('bg-video-file-name')
  if (videoName) {
    const name = state.video?.name || ''
    videoName.textContent = name || '未选择'
    videoName.classList.toggle('has-file', Boolean(name))
  }
}

function setKind(kind) {
  state.kind = kind
  saveState()
  apply()
  syncPreview()
}

function setPreset(id) {
  state.preset = id
  state.kind = 'preset'
  saveState()
  apply()
  syncPreview()
}

async function useImageFile(file) {
  if (!file) return
  if (!file.type.startsWith('image/')) {
    toast('请选择图片文件')
    return
  }
  if (file.size > MAX_IMAGE_BYTES) {
    toast('图片超过 12 MB，换一张小一点的')
    return
  }
  try {
    await idbPut('image', file)
  } catch {
    toast('浏览器不允许保存这张图，换一张试试')
    return
  }
  state.image = { store: 'idb', name: file.name }
  state.kind = 'image'
  saveState()
  setImageUrl(URL.createObjectURL(file))
  apply()
  syncPreview()
  toast('背景已换成这张图')
}

async function useVideoFile(file) {
  if (!file) return
  if (!file.type.startsWith('video/')) {
    toast('请选择视频文件')
    return
  }
  if (file.size > MAX_VIDEO_BYTES) {
    toast('视频超过 120 MB，先压一下再放')
    return
  }
  try {
    await idbPut('video', file)
  } catch {
    toast('浏览器不允许保存这段视频，换一段试试')
    return
  }
  state.video = { store: 'idb', name: file.name }
  state.kind = 'video'
  saveState()
  setVideoUrl(URL.createObjectURL(file))
  apply()
  syncPreview()
  toast('背景已换成这段视频')
}

function useImageUrl(url) {
  const value = String(url || '').trim()
  if (!value) {
    toast('先粘贴一个图片地址')
    return
  }
  state.image = { url: value, name: '外链图片' }
  state.kind = 'image'
  saveState()
  setImageUrl(value)
  apply()
  syncPreview()
  toast('背景已换成这张图')
}

function useVideoUrl(url) {
  const value = String(url || '').trim()
  if (!value) {
    toast('先粘贴一个视频地址')
    return
  }
  state.video = { url: value, name: '外链视频' }
  state.kind = 'video'
  saveState()
  setVideoUrl(value)
  apply()
  syncPreview()
  toast('背景已换成这段视频')
}

async function reset() {
  state = { ...DEFAULT_STATE }
  saveState()
  setImageUrl(null)
  setVideoUrl(null)
  await Promise.all([idbDelete('image'), idbDelete('video')])
  const imageFile = $('bg-image-file')
  const videoFile = $('bg-video-file')
  const imageUrlInput = $('bg-image-url')
  const videoUrlInput = $('bg-video-url')
  if (imageFile) imageFile.value = ''
  if (videoFile) videoFile.value = ''
  if (imageUrlInput) imageUrlInput.value = ''
  if (videoUrlInput) videoUrlInput.value = ''
  apply()
  syncPreview()
  toast('背景已恢复默认')
}

/* ---------- drawer ---------- */

function isDrawerOpen() {
  const drawer = $('bg-drawer')
  return Boolean(drawer && !drawer.classList.contains('hidden'))
}

function openDrawer(trigger) {
  const drawer = $('bg-drawer')
  const scrim = $('bg-scrim')
  if (!drawer) return
  lastFocus = trigger || document.activeElement
  drawer.classList.remove('hidden')
  scrim?.classList.remove('hidden')
  $('open-bg')?.setAttribute('aria-expanded', 'true')
  $('bg-quick')?.setAttribute('aria-expanded', 'true')
  document.body.classList.add('drawer-open')
  syncPreview()
  const first = drawer.querySelector('.bg-kind[aria-checked="true"]') || drawer.querySelector('button, input')
  if (first) setTimeout(() => first.focus(), 30)
}

function closeDrawer() {
  const drawer = $('bg-drawer')
  const scrim = $('bg-scrim')
  if (!drawer) return
  drawer.classList.add('hidden')
  scrim?.classList.add('hidden')
  $('open-bg')?.setAttribute('aria-expanded', 'false')
  $('bg-quick')?.setAttribute('aria-expanded', 'false')
  document.body.classList.remove('drawer-open')
  if (previewVideo) previewVideo.pause()
  if (lastFocus && typeof lastFocus.focus === 'function') lastFocus.focus()
}

function toggleDrawer(trigger) {
  if (isDrawerOpen()) closeDrawer()
  else openDrawer(trigger)
}

/* ---------- boot ---------- */

function initBackground() {
  state = loadState()
  watchMediaErrors()
  apply()

  const swatches = $('bg-swatches')
  if (swatches) {
    for (const preset of PRESETS) {
      const button = el('button', {
        class: 'bg-swatch',
        type: 'button',
        role: 'radio',
        'aria-checked': 'false',
        'aria-label': preset.label,
        title: preset.label,
        'data-preset': preset.id,
        onclick: () => setPreset(preset.id),
      })
      button.style.background = preset.swatch
      swatches.append(button)
    }
  }

  for (const kind of document.querySelectorAll('.bg-kind')) {
    kind.addEventListener('click', () => setKind(kind.dataset.bgKind))
  }

  $('bg-image-file')?.addEventListener('change', (event) => useImageFile(event.target.files?.[0]))
  $('bg-video-file')?.addEventListener('change', (event) => useVideoFile(event.target.files?.[0]))

  // Hidden inputs can't be clicked by a label anymore (the label would need to
  // wrap them), so the visible buttons proxy the click and the name readout
  // replaces the OS's "No file chosen".
  const pickers = [
    ['bg-image-pick', 'bg-image-file', 'bg-image-file-name'],
    ['bg-video-pick', 'bg-video-file', 'bg-video-file-name'],
  ]
  for (const [buttonId, inputId, nameId] of pickers) {
    const button = $(buttonId)
    const input = $(inputId)
    const label = $(nameId)
    button?.addEventListener('click', () => input?.click())
    input?.addEventListener('change', () => {
      const file = input.files?.[0]
      if (!label) return
      label.textContent = file ? file.name : '未选择'
      label.classList.toggle('has-file', Boolean(file))
    })
  }
  $('bg-image-apply')?.addEventListener('click', () => useImageUrl($('bg-image-url')?.value))
  $('bg-video-apply')?.addEventListener('click', () => useVideoUrl($('bg-video-url')?.value))
  $('bg-image-url')?.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault()
      useImageUrl(event.target.value)
    }
  })
  $('bg-video-url')?.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault()
      useVideoUrl(event.target.value)
    }
  })

  $('bg-blur')?.addEventListener('input', (event) => {
    state.blur = clamp(Number(event.target.value) || 0, 0, 24)
    saveState()
    apply()
  })
  $('bg-dim')?.addEventListener('input', (event) => {
    state.dim = clamp(Number(event.target.value) || 0, 0, 70)
    saveState()
    apply()
  })

  $('bg-reset')?.addEventListener('click', reset)
  $('bg-close')?.addEventListener('click', closeDrawer)
  $('bg-scrim')?.addEventListener('click', closeDrawer)
  $('open-bg')?.addEventListener('click', (event) => toggleDrawer(event.currentTarget))
  $('bg-quick')?.addEventListener('click', (event) => toggleDrawer(event.currentTarget))

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && isDrawerOpen()) {
      event.stopPropagation()
      closeDrawer()
      return
    }
    if (event.key !== 'b' && event.key !== 'B') return
    if (event.metaKey || event.ctrlKey || event.altKey) return
    const tag = document.activeElement?.tagName?.toLowerCase()
    if (tag === 'input' || tag === 'textarea' || tag === 'select' || document.activeElement?.isContentEditable) return
    if (document.querySelector('.modal-backdrop:not(.hidden)')) return
    event.preventDefault()
    toggleDrawer(document.activeElement)
  })

  // Paint the icon slots index.html leaves empty (rail button, topbar button,
  // drawer close). They carry data-ico so no markup logic leaks into here.
  for (const slot of document.querySelectorAll('[data-ico]')) {
    const name = slot.dataset.ico
    if (!name) continue
    slot.replaceWith(icon(name, slot.className || 'ico'))
  }

  hydrateMedia()
}

export { PRESETS, closeDrawer, initBackground, openDrawer, toggleDrawer }
