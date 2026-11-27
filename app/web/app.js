const $ = (id) => document.getElementById(id)

import { createMic, micSupported } from '/mic.js'
import { createLife } from '/life.js'

const canvas = $('stage-canvas')
const poster = $('poster')
const log = $('log')
const subtitle = $('subtitle')
const input = $('input')
const composer = $('composer')
const sendBtn = $('send-btn')
const stopBtn = $('stop-btn')
const resetBtn = $('reset-btn')
const connState = $('conn-state')
const meter = $('mouth-meter')
const hint = $('hint')
const toast = $('toast')
const charName = $('char-name')
const voiceName = $('voice-name')
const chatTitle = $('chat-title')
const onair = $('onair')
const logEmpty = $('log-empty')

const EXPRESSION_LABELS = {
  smile: '笑', shy: '害羞', angry: '生气', sad: '难过', surprised: '惊讶', neutral: '自然',
}
const ACTION_LABELS = { nod: '点头', shake: '摇头', tilt: '歪头', hop: '跳一下', shy: '害羞' }

const stageId = new URLSearchParams(location.search).get('stage') || 'default'

/* ---------- tabs ---------- */

// The rail has three panels; the tabs choose which one is on screen. Filtering
// is CSS (`data-tab` on `.app`), so a tab click never re-renders or tears down
// a live socket — it only changes what is visible.
const app = document.querySelector('.app')
for (const tab of document.querySelectorAll('.tab')) {
  tab.onclick = () => {
    const name = tab.dataset.tab
    app.dataset.tab = name
    for (const other of document.querySelectorAll('.tab')) {
      other.classList.toggle('active', other === tab)
    }
    // A closed <details> hides its body even when its panel is selected, which
    // reads as an empty rail. Open the selected panel's disclosure.
    const panel = document.querySelector(`[data-panel="${name}"]`)
    if (panel?.tagName === 'DETAILS') panel.open = true
  }
}

let player = null
let speech = null
let socket = null
let character = null
let unlocked = false
let pendingUnlock = []
let toastTimer = 0
let reconnectDelay = 600
let activeUtterance = null
let lastInfo = null
let greeted = false
let mic = null
let life = null

/* ---------- avatar ---------- */

async function boot() {
  const info = await fetch(`/api/config?stage=${encodeURIComponent(stageId)}`).then((r) => r.json())
  character = info.character
  lastInfo = info
  charName.textContent = character?.name || '数字人'
  chatTitle.textContent = character?.name || '数字人'
  const providerName = info.voice?.providerName
  voiceName.textContent = info.voice?.voice ? `语音 · ${info.voice.voice}` : '语音不可用'
  if (!info.voice?.provider) voiceName.textContent = '语音不可用（仅字幕）'
  else if (providerName) voiceName.title = providerName
  if (character?.cover) poster.src = character.cover
  document.title = `${character?.name || '数字人'} · 舞台`
  renderQuickActions(info)
  renderDebugPanel(info)
  renderSuggestions()
  applyStageLook(info)
  syncEmpty()
  setupMic(info.voiceInput)
  life = createLife({ stageId, info, canvas, send: (payload) => send(payload) })
  window.__life = life

  if (!character?.url) {
    note('还没有绑定模型。去 /admin 上传或选择模型。')
    return
  }

  const ready =
    character.format === 'cubism' || character.format === 'cubism2'
      ? await bootCubism(character.format)
      : await bootLivliv()
  if (!ready) return

  requestAnimationFrame(updateMeter)
  connect()
}

async function bootLivliv() {
  const { Player } = await import('/assets/player/index.js')
  const { createSpeech } = await import('/assets/player/voice.js')
  if (!Player.isSupported()) {
    note('这个浏览器没有 WebGL2，数字人无法显示。')
    return false
  }
  // followPointer is off: the life director owns attention now, so its pointer
  // priority, dead zone and presence rules are the only thing moving her gaze.
  player = new Player(canvas, { idle: true, followPointer: false })
  speech = createSpeech(player, { motion: 1 })
  life?.setPlayer(player)
  try {
    await player.load(character.url, { poster: character.cover || undefined })
    poster.classList.add('gone')
    return true
  } catch (error) {
    note(`角色加载失败：${error.message}`)
    return false
  }
}

async function bootCubism(format) {
  const legacy = format === 'cubism2'
  // Both cores are global scripts rather than npm packages. The Cubism 2
  // engine refuses to evaluate without `window.Live2D`, so load it first.
  const core = legacy ? 'live2d.min.js' : 'live2dcubismcore.min.js'
  await new Promise((resolve, reject) => {
    const script = document.createElement('script')
    script.src = `/assets/core/${core}`
    script.onload = resolve
    script.onerror = () => reject(new Error('Cubism Core 加载失败'))
    document.head.append(script)
  })

  const entry = legacy ? 'cubism2.js' : 'cubism.js'
  const { CubismStage } = await import(`/assets/cubism/${entry}`)
  if (!CubismStage.isSupported()) {
    note('这个浏览器没有 WebGL2，数字人无法显示。')
    return false
  }
  player = new CubismStage(canvas)
  window.__stage = player
  try {
    await player.load(character.url, { mapping: character.mapping, view: character.view })
    poster.classList.add('gone')
    speech = createCubismSpeech(player)
    life?.setPlayer(player)
    addEventListener('resize', () => player.resize?.())
    return true
  } catch (error) {
    note(`${legacy ? 'Cubism 2' : 'Cubism'} 模型加载失败：${error.message}`)
    return false
  }
}

function note(message) {
  hint.textContent = message
  hint.classList.add('show')
}

/** Scene, subtitle and camera settings arrive as data, not as a rebuild. */
function applyStageLook(info) {
  const subtitleCfg = info.subtitle || {}
  if (subtitleCfg.size) subtitle.style.fontSize = `${subtitleCfg.size}px`
  if (subtitleCfg.color) subtitle.style.color = subtitleCfg.color
  if (subtitleCfg.enabled === false) subtitle.hidden = true

  const scene = info.scene || {}
  if (scene.background) {
    const panel = document.querySelector('.stage-panel')
    panel.style.backgroundImage = `url("${scene.background}")`
    panel.style.backgroundSize = 'cover'
    panel.style.backgroundPosition = 'center'
    panel.classList.add('has-bg')
  }
  if (scene.transparent) document.body.classList.add('transparent-stage')

  const camera = info.camera || {}
  if (player?.setCamera) player.setCamera(camera)
}

/* The greeting is a real utterance: the backend synthesises it so she speaks
   it with the stage voice instead of it being a silent line of text. */
async function greetOnce(greeting, force = false) {
  const line = String(greeting || '').trim()
  if (!line) return
  if (greeted && !force) return
  greeted = true
  try {
    await fetch(`/v1/stage/${encodeURIComponent(stageId)}/utterances`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: line, priority: 'queue' }),
    })
  } catch { /* the stage still works without the greeting */ }
}

function updateMeter() {
  meter.style.width = `${Math.round(Math.min(1, speech ? speech.level : 0) * 100)}%`
  requestAnimationFrame(updateMeter)
}

function renderQuickActions(info) {
  const row = $('quick-actions')
  row.replaceChildren()
  // Use the model's own motions. Hard-coding 点头/摇头 only worked for models
  // that happened to have those groups; Haru has none, so its buttons used to
  // fire random TapBody clips. Rem has 53 non-idle clips in three groups, so
  // take one clip per group: four buttons should be four different moves.
  const motions = (info.motions || []).filter((item) => !item.idle)
  if (!motions.length) {
    row.hidden = true
    return
  }
  row.hidden = false
  const seen = new Set()
  const picks = motions.filter((motion) => {
    const key = motion.word || motion.group || motion.id
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
  for (const motion of picks.slice(0, 4)) {
    const button = document.createElement('button')
    button.textContent = motionLabel(motion)
    button.title = `${motion.group} #${motion.index}`
    button.onclick = () => act(motion.id)
    row.append(button)
  }
}

function motionLabel(motion) {
  return ACTION_LABELS[motion.word] || motion.label || motion.id
}

function renderDebugPanel(info) {
  const available = new Set((character?.expressions || []).map((item) => item.id))
  // mapping is {businessWord: modelId}; a word is usable when it has a target
  const mappedWords = new Set(
    Object.entries(character?.mapping?.expressions || {})
      .filter(([, target]) => target)
      .map(([word]) => word),
  )
  const exprRow = $('expr-row')
  exprRow.replaceChildren()
  for (const id of info.expressions || []) {
    if (id !== 'neutral' && !mappedWords.has(id) && !available.has(id)) continue
    const button = document.createElement('button')
    button.textContent = EXPRESSION_LABELS[id] || id
    button.onclick = () => express(id === 'neutral' ? null : id)
    exprRow.append(button)
  }

  const actRow = $('act-row')
  actRow.replaceChildren()
  const motions = (info.motions || []).filter((item) => !item.idle)
  for (const motion of motions) {
    const button = document.createElement('button')
    button.textContent = motionLabel(motion)
    button.onclick = () => act(motion.id)
    actRow.append(button)
  }
}

function renderSuggestions() {
  const box = $('suggestions')
  // The stage owns its quick questions; the backend sends them so different
  // stages can offer different openings instead of one hard-coded list.
  const ideas = (lastInfo?.suggestions?.length ? lastInfo.suggestions : [])
  box.replaceChildren()
  box.hidden = ideas.length === 0
  for (const idea of ideas) {
    const button = document.createElement('button')
    button.textContent = idea
    button.onclick = () => {
      unlockAudio()
      ask(idea)
    }
    box.append(button)
  }
}

function mapped(action) {
  return character?.mapping?.actions?.[action] || action
}

function act(action, strength = 1) {
  if (!player || !action) return
  // `action` is either a business word (nod) or a concrete motion id
  // (TapBody#0). Only the former needs the mapping table.
  const target = action.includes('#') ? action : mapped(action)
  player.act(target, strength)
  const motion = (lastInfo?.motions || []).find((item) => item.id === target)
  flash(motion ? motionLabel(motion) : action, '动作')
}

function express(id) {
  if (!player) return
  player.setExpression(id ? character?.mapping?.expressions?.[id] || id : null)
  flash(id || 'neutral', '表情')
}

function flash(text, kind) {
  // `text` can be a business word (smile) or a model id (F01); the latter is
  // noise for a viewer, so fall back to just the kind.
  const label = EXPRESSION_LABELS[text] || ACTION_LABELS[text] || (/^[A-Z]\d+$/.test(text) ? '' : text)
  toast.textContent = label ? `${kind} · ${label}` : kind
  toast.classList.add('show')
  clearTimeout(toastTimer)
  toastTimer = window.setTimeout(() => toast.classList.remove('show'), 1100)
}

/* ---------- audio ---------- */

/**
 * Speech for the Cubism renderer: same interface as the LivLiv player's
 * createSpeech (say / stop / unlock / level), so playUtterance stays one path.
 *
 * Playback goes through the engine's speak(), which owns the audio element and
 * the analyser. That matters: the engine only drives the model's LipSync group
 * while `motionManager.currentAudio` is set, so a hand-rolled Audio object
 * produces sound but no mouth movement.
 */
function createCubismSpeech(stage) {
  let busy = false
  let generation = 0
  let onIdle = null

  return {
    get level() { return stage.level || 0 },
    get vowel() { return 0 },
    get busy() { return busy },
    get stream() { return null },
    onIdle: null,
    volume: 1,
    // Browsers need a user gesture before audio; the engine's @pixi/sound
    // context is unlocked by the same pointerdown that calls this.
    unlock() {},
    say(url, hooks = {}) {
      const mine = ++generation
      busy = true
      stage.speak(url, {
        onStart: () => hooks.onStart?.(),
        onEnd: () => {
          if (mine !== generation) return
          busy = false
          hooks.onEnd?.()
          onIdle?.()
        },
        onFail: () => {
          if (mine !== generation) return
          busy = false
          hooks.onFail?.()
        },
      })
    },
    stop() {
      generation += 1
      busy = false
      stage.stopSpeaking?.()
      stage.model?.stopSpeaking?.()
    },
    dispose() { this.stop() },
  }
}

function unlockAudio() {
  if (unlocked || !speech) return
  speech.unlock()
  unlocked = true
  const queued = pendingUnlock
  pendingUnlock = []
  for (const run of queued) run()
}

addEventListener('pointerdown', unlockAudio, { once: true })
addEventListener('keydown', unlockAudio, { once: true })

function withAudio(run) {
  if (unlocked) run()
  else pendingUnlock.push(run)
}

/* ---------- voice input ---------- */

/**
 * Three ways to ask, one conversation:
 *
 *  1. 语音唤醒 — the mic stays open, the server spots the wake word and ends
 *     sentences with VAD. Speaking during her reply barges in.
 *  2. 按住说话 — hold the mic button. Pressing it during her reply barges in.
 *  3. 打字 — the composer, always available.
 *
 * All three end in the same `turn_start → reply → utterance` flow, so the
 * interrupt rules are identical whichever one fired.
 */
function setupMic(voiceInput) {
  const button = $('mic-btn')
  const wakeButton = $('wake-btn')
  const testLink = $('wake-test-link')
  if (testLink) {
    // Keep the tester on the stage you are debugging.
    testLink.href = `/wake-test.html?stage=${encodeURIComponent(stageId)}`
  }
  if (!button) return
  if (!voiceInput?.enabled) {
    button.hidden = true
    if (wakeButton) wakeButton.hidden = true
    return
  }
  button.hidden = false
  if (!micSupported()) {
    button.disabled = true
    button.title = '这个浏览器不支持录音（需要 HTTPS 或 localhost）'
    if (wakeButton) wakeButton.hidden = true
    return
  }

  mic = createMic({
    stageId,
    sampleRate: voiceInput.sampleRate || 16000,
    onEvent: handleVoiceEvent,
    onError: (error) => {
      vdLog(`麦克风/连接出错：${error.message || error}`, 'bad')
      note(`麦克风：${error.message || error}`)
      setMicState('idle')
      syncWakeButton(false)
    },
    onLevel: (level) => {
      setMicLevel(level)
      vdSetLevel(level)
      // Standby has no other feedback, so show that audio is actually arriving.
      // Silent here means the microphone is dead, not that the keyword missed.
      const status = $('mic-status')
      if (!status || micState === 'transcribing') return
      if (level > 0.02) status.dataset.live = 'on'
      else if (status.dataset.live !== 'hold') status.dataset.live = 'off'
    },
    onStatus: (event, detail) => vdLog(detail ? `${event}：${detail}` : event),
  })

  // Console handle for the question "为什么这里没那边灵敏": shows whether the
  // browser detector is actually keeping up with the microphone.
  window.__voiceDebug = () => ({
    mode: mic.mode,
    local: mic.localWake,
    uploading: mic.uploading,
    dropped: mic.wakeDropped,
    blocks: mic.wakeBlocks,
    backlog: mic.wakeBacklog,
    decodeMs: Math.round(mic.wakeDecodeMs * 10) / 10,
  })

  const wakeReady = Boolean(voiceInput.wake?.enabled && voiceInput.wake?.ready && voiceInput.wake?.vadReady)
  const wakeWords = (voiceInput.wake?.keywords || []).join(' / ')
  // Remember the operator's choice across reloads. Otherwise every page load
  // starts with the mic off and "喊了没反应" just means "the switch is off".
  const WAKE_PREF = `avatar.wake.${stageId}`
  const rememberWake = (on) => {
    try {
      if (on) localStorage.setItem(WAKE_PREF, '1')
      else localStorage.removeItem(WAKE_PREF)
    } catch { /* private mode: the switch still works this session */ }
  }

  const toggleWake = async () => {
    unlockAudio()
    if (mic.listening) {
      mic.stopPcm()
      syncWakeButton(false)
      setMicState('idle')
      const status = $('mic-status')
      if (status) {
        status.textContent = ''
        delete status.dataset.live
      }
      setMicLevel(0)
      rememberWake(false)
      document.documentElement.dataset.wake = 'off'
      return
    }
    voiceDebug.started = Date.now()
    voiceDebug.peak = 0
    const ok = await mic.startPcm(voiceInput.wake)
    syncWakeButton(ok)
    rememberWake(ok)
    // Readiness signal for tests and for the debug panel: "local" means the
    // WASM detector finished loading and standby uploads nothing.
    document.documentElement.dataset.wake = ok ? (mic.localWake ? 'local' : 'server') : 'off'
    if (ok) {
      vdLog(`常听已开启，喊「${wakeWords}」唤醒`, 'hit')
      note(`常听已开启，喊「${wakeWords}」唤醒`)
    }
  }

  if (wakeButton) {
    wakeButton.hidden = !wakeReady
    wakeButton.title = wakeReady ? `开启常听，喊「${wakeWords}」唤醒` : '唤醒模型未安装'
    wakeButton.onclick = toggleWake
  }
  syncWakeButton(false)

  // Auto-resume on load if it was left on. Browsers keep a prior mic grant for
  // this origin, so this normally succeeds silently; if it does not, the
  // toggle just stays off and the first click explains why.
  if (wakeReady) {
    let wanted = false
    try { wanted = localStorage.getItem(WAKE_PREF) === '1' } catch { /* ignore */ }
    if (wanted) {
      voiceDebug.started = Date.now()
      mic.startPcm(voiceInput.wake).then((ok) => {
        syncWakeButton(ok)
        document.documentElement.dataset.wake = ok ? (mic.localWake ? 'local' : 'server') : 'off'
        if (ok) vdLog('上次的常听已自动恢复', 'hit')
        if (!ok) rememberWake(false)
      })
    }
  }

  const start = async () => {
    unlockAudio()
    // Cut her off the moment the button goes down, not when the audio arrives.
    if (activeUtterance || onair.classList.contains('show')) mic.bargeIn()
    const ok = await mic.startPtt()
    if (ok) setMicState('recording')
  }
  const stop = () => {
    mic.stopPtt()
  }

  // Hold-to-talk on mouse/touch, hold Space on keyboard.
  button.addEventListener('pointerdown', (event) => {
    event.preventDefault()
    button.setPointerCapture?.(event.pointerId)
    start()
  })
  button.addEventListener('pointerup', (event) => {
    event.preventDefault()
    stop()
  })
  button.addEventListener('pointercancel', stop)
  button.addEventListener('keydown', (event) => {
    if (event.code === 'Space' && !event.repeat) {
      event.preventDefault()
      start()
    }
  })
  button.addEventListener('keyup', (event) => {
    if (event.code === 'Space') {
      event.preventDefault()
      stop()
    }
  })
  addEventListener('blur', stop)
}

let micState = 'idle'

/* ---------- voice debug panel ---------- */

/**
 * A visible record of the voice state machine.
 *
 * "喊了没反应" is ambiguous from the outside: the mic may be off, the socket
 * may be down, audio may not be arriving, or the keyword may simply not match.
 * Each of those shows up as a different line here, so the answer is on screen
 * instead of in a console nobody has open.
 */
const voiceDebug = {
  counts: { standby: 0, listening: 0, capturing: 0, transcribing: 0, heard: 0 },
  lastLevel: 0,
  peak: 0,
  started: 0,
  frames: 0,
  framesAt: 0,
  rate: 0,
  lines: [],
}

function vdLog(text, kind = 'info') {
  const list = $('vd-log')
  voiceDebug.lines.push({ text, kind, at: new Date() })
  if (voiceDebug.lines.length > 40) voiceDebug.lines.shift()
  if (!list) return
  const row = document.createElement('li')
  row.className = `vd-${kind}`
  row.textContent = `${new Date().toLocaleTimeString('zh-CN', { hour12: false })}  ${text}`
  list.prepend(row)
  while (list.childElementCount > 40) list.lastElementChild.remove()
  console.info('[voice]', text)
}

function vdSetState(state, detail = '') {
  const badge = $('vd-state')
  if (badge) {
    badge.textContent = state
    badge.dataset.state = state
  }
  const meta = $('vd-meta')
  if (meta) {
    const elapsed = voiceDebug.started ? ` · 已开 ${Math.round((Date.now() - voiceDebug.started) / 1000)}s` : ''
    // Where wake runs and whether audio is leaving the machine. With local
    // wake, standby uploads nothing — worth stating, since "音量条在动但没反应"
    // means something different in each mode.
    const where = mic?.listening
      ? (mic.localWake ? ` · 唤醒在本地${mic.uploading ? '（对话中，上传中）' : '（待机，不上传）'}` : ' · 唤醒在服务端')
      : ''
    // Dropped blocks mean the detector is not hearing all of the audio, which
    // looks exactly like "唤醒不灵敏". Surface it instead of only in a getter.
    const lost = mic?.wakeDropped ? ` · 掉帧 ${mic.wakeDropped}` : ''
    meta.textContent = (detail || '') + elapsed + where + lost
  }
  if (state in voiceDebug.counts) {
    voiceDebug.counts[state] += 1
    renderCounts()
  }
}

function renderCounts() {
  const box = $('vd-counts')
  if (!box) return
  const c = voiceDebug.counts
  // "帧/秒" is the decisive number: 0 means no audio is reaching the page at
  // all (mic off, wrong device, muted), which is a different problem from
  // "audio arrives but the wake word never matches".
  box.textContent =
    `待机 ${c.standby} · 唤醒 ${c.listening} · 录音 ${c.capturing} · 识别 ${c.transcribing} · 出文本 ${c.heard}` +
    ` · ${voiceDebug.rate}/秒帧 · 峰值 ${voiceDebug.peak.toFixed(3)}`
}

function vdSetLevel(level) {
  voiceDebug.lastLevel = level
  if (level > voiceDebug.peak) voiceDebug.peak = level
  const bar = $('vd-level')
  if (bar) bar.style.width = `${Math.min(100, Math.round(level * 220))}%`
  voiceDebug.frames += 1
  const now = Date.now()
  if (!voiceDebug.framesAt) voiceDebug.framesAt = now
  if (now - voiceDebug.framesAt >= 1000) {
    voiceDebug.rate = Math.round((voiceDebug.frames * 1000) / (now - voiceDebug.framesAt))
    voiceDebug.frames = 0
    voiceDebug.framesAt = now
    renderCounts()
  }
}

function syncWakeButton(on) {
  const button = $('wake-btn')
  if (!button) return
  button.dataset.state = on ? 'on' : 'off'
  button.setAttribute('aria-pressed', on ? 'true' : 'false')
  button.querySelector('.wake-label').textContent = on ? '常听中' : '语音唤醒'
}

function setMicLevel(level) {
  const button = $('mic-btn')
  if (button) button.style.setProperty('--mic-level', String(Math.min(1, level * 2.2)))
  // The wake button gets the same meter, since that is the one on screen while
  // 常听 is running.
  const wake = $('wake-btn')
  if (wake) wake.style.setProperty('--mic-level', String(Math.min(1, level * 2.2)))
}

function setMicState(state) {
  micState = state
  const button = $('mic-btn')
  if (!button) return
  button.dataset.state = state
  const titles = {
    idle: '按住说话（也可以直接打字）',
    recording: '松开结束',
    capturing: '正在听…',
    listening: '等待你说话',
    transcribing: '识别中…',
  }
  button.title = titles[state] || titles.idle
  if (state === 'recording' || state === 'capturing') setOnAir(false)
}

function handleVoiceEvent(data) {
  if (data.type !== 'voice') return
  const status = $('mic-status')
  if (data.level !== undefined) {
    vdSetLevel(data.level)
    if (data.state) vdSetState(data.state)
    return
  }
  const detail = data.wake ? `唤醒词：${data.wake}` : data.error || data.bargeIn || data.reason || ''
  vdSetState(data.state || '?', detail)
  switch (data.state) {
    case 'ready':
      vdLog(`已连接（唤醒模型 ${data.wakeReady ? '就绪' : '缺失'} · VAD ${data.vadReady ? '就绪' : '缺失'}）`)
      break
    case 'standby':
      vdLog(data.reason === 'timeout' ? '静默超时，回到待机' : '待机，等唤醒词')
      setMicState('idle')
      if (status) status.textContent = '待机 · 喊名字唤醒'
      break
    case 'listening':
      vdLog(data.wake ? `唤醒命中「${data.wake}」，开始听你说话` : '继续听你说话', 'hit')
      setMicState('listening')
      if (status) status.textContent = data.wake ? `已唤醒 · ${data.wake}` : '请说话'
      if (data.wake) flash(data.wake, '唤醒')
      break
    case 'capturing':
      vdLog('检测到人声，开始录音', 'hit')
      // During a push-to-talk press the button is already in its own
      // "recording" state; the server's VAD state must not overwrite it.
      setMicState(mic?.pttActive ? 'recording' : 'capturing')
      if (status) status.textContent = '正在听…'
      break
    case 'transcribing':
      vdLog('录音结束，送去识别')
      setMicState('transcribing')
      if (status) status.textContent = '识别中…'
      break
    case 'heard':
      vdLog(`识别结果：${data.text || '（空）'}`, 'hit')
      if (data.text) addMessage(data.text, 'user')
      if (status) status.textContent = ''
      break
    case 'off':
    case 'idle':
      vdLog('麦克风关闭')
      setMicState('idle')
      if (status) {
        status.textContent = ''
        delete status.dataset.live
      }
      break
    default:
      vdLog(`未知状态：${data.state}`)
      break
  }
  if (data.bargeIn) vdLog(`打断已触发（${data.bargeIn}）`, 'hit')
  if (data.error) {
    vdLog(`错误：${data.error}`, 'bad')
    setMicState('idle')
    note(`语音：${data.error}`)
  }
}

/* ---------- chat ---------- */

function addMessage(text, who = 'bot') {
  const node = document.createElement('div')
  node.className = `msg ${who}`
  node.textContent = text
  log.append(node)
  log.scrollTop = log.scrollHeight
  syncEmpty()
  return node
}

function syncEmpty() {
  logEmpty.hidden = log.childElementCount > 0
}

function setConn(state, label) {
  connState.dataset.state = state
  connState.textContent = label
}

function setOnAir(on) {
  onair.classList.toggle('show', Boolean(on))
}

function ask(text) {
  const question = text.trim()
  if (!question) return
  addMessage(question, 'user')
  input.value = ''
  send({ type: 'ask', text: question })
}

composer.addEventListener('submit', (event) => {
  event.preventDefault()
  unlockAudio()
  ask(input.value)
})

input.addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    unlockAudio()
    ask(input.value)
  }
})

stopBtn.onclick = () => {
  if (speech) speech.stop()
  clearSubtitle()
  setOnAir(false)
  send({ type: 'stop' })
}

resetBtn.onclick = () => {
  unlockAudio()
  if (speech) speech.stop()
  clearSubtitle()
  setOnAir(false)
  send({ type: 'reset' })
}

function clearSubtitle() {
  subtitle.textContent = ''
  subtitle.classList.remove('live')
  setOnAir(false)
}

/* ---------- websocket ---------- */

function connect() {
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
  socket = new WebSocket(`${scheme}://${location.host}/ws?stage=${encodeURIComponent(stageId)}`)

  socket.onopen = () => {
    reconnectDelay = 600
    setConn('ok', '已连接')
  }
  socket.onclose = () => {
    setConn('warn', '重连中')
    setOnAir(false)
    setTimeout(connect, reconnectDelay)
    reconnectDelay = Math.min(6000, reconnectDelay * 1.6)
  }
  socket.onerror = () => { setConn('err', '连接出错') }
  socket.onmessage = (event) => {
    try {
      handle(JSON.parse(event.data))
    } catch { /* ignore */ }
  }
}

function send(payload) {
  if (!socket || socket.readyState !== WebSocket.OPEN) {
    addMessage('还没连上服务器，稍等一下。', 'sys')
    return
  }
  socket.send(JSON.stringify(payload))
}

function handle(data) {
  switch (data.type) {
    case 'ready':
      if (data.character?.name) charName.textContent = data.character.name
      setConn('ok', '已连接')
      greetOnce(data.greeting)
      break
    case 'turn_start':
      sendBtn.disabled = true
      life?.activity('keyboard')
      break
    case 'reply':
      addMessage(String(data.text || '').replace(/\[[a-zA-Z_]+\]/g, ''), 'bot')
      break
    case 'utterance.started':
      life?.onSpeechStart()
      playUtterance(data)
      break
    case 'utterance.ended':
    case 'utterance.canceled':
      life?.onSpeechEnd()
      if (data.status === 'canceled' && speech) speech.stop()
      setOnAir(false)
      break
    case 'turn_end':
      sendBtn.disabled = false
      break
    case 'stopped':
      sendBtn.disabled = false
      break
    case 'interrupted':
      // She was cut off because the user started speaking. Stop the mouth now;
      // the new question arrives as its own turn_start when recognition ends.
      life?.onSpeechEnd()
      if (speech) speech.stop()
      clearSubtitle()
      setOnAir(false)
      sendBtn.disabled = false
      break
    case 'reset':
      life?.onSpeechEnd()
      log.textContent = ''
      syncEmpty()
      clearSubtitle()
      setOnAir(false)
      sendBtn.disabled = false
      greetOnce(lastInfo?.greeting, true)
      break
    case 'error':
      addMessage(data.message, 'sys')
      sendBtn.disabled = false
      break
    case 'life':
      // A proactive line. The utterance events that follow drive the mouth and
      // subtitles; this only tags it in the log so it does not look like a reply
      // to a question nobody asked.
      if (data.text) addMessage(data.text, 'life')
      break
  }
}

function playUtterance(data) {
  const text = String(data.text || '').trim()
  if (!text) return
  // Warm the next clip while this one plays, so a multi-sentence reply does not
  // stutter between sentences.
  if (data.next?.audioUrl) {
    const warm = new Audio(data.next.audioUrl)
    warm.preload = 'auto'
    warm.load()
  }

  const start = () => {
    activeUtterance = data.utteranceId
    subtitle.textContent = text
    subtitle.classList.add('live')
    setOnAir(true)
    if (data.expression) express(data.expression)
    for (const action of data.actions || []) act(action)
  }
  const finish = () => {
    send({ type: 'played', utteranceId: data.utteranceId })
    if (activeUtterance !== data.utteranceId) return
    // Keep the line, drop only the highlight: captions are readable while
    // idle (terminal / 听障 accessibility), and brighten again when she
    // speaks the next sentence.
    subtitle.classList.remove('live')
    setOnAir(false)
  }

  if (!data.audioUrl) {
    start()
    window.setTimeout(finish, Math.max(1400, Math.min(9000, text.length * 190)))
    return
  }

  // speech queues clips back to back, so the audio has no gap between sentences
  if (unlocked) {
    speech.say(data.audioUrl, { onStart: start, onEnd: finish, onFail: finish })
    return
  }
  // Browsers block audio until the first gesture. Show the line and run the
  // expression now, and keep the clip so it is not lost: the greeting would
  // otherwise sit invisible in a queue until the user happens to click.
  start()
  const held = data
  pendingUnlock.push(() => {
    if (activeUtterance !== held.utteranceId) return
    // The line was shown while the clip waited for a gesture. Show it again
    // (and highlight it) when the audio really starts.
    speech.say(held.audioUrl, {
      onStart: () => {
        activeUtterance = held.utteranceId
        subtitle.textContent = text
        subtitle.classList.add('live')
        setOnAir(true)
      },
      onEnd: finish,
      onFail: finish,
    })
  })
  window.setTimeout(() => {
    if (unlocked || activeUtterance !== held.utteranceId) return
    finish()
  }, Math.max(1600, Math.min(9000, text.length * 190)))
}

boot().catch((error) => {
  console.error(error)
  note(`启动失败：${error.message}`)
})
