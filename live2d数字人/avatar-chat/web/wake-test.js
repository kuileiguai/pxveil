/**
 * 唤醒自检。
 *
 * 三段分开验证，因为它们在故障时长得一模一样：
 *
 *   1. 浏览器音量 —— 用 AudioWorklet 自己算峰值。跳动只证明麦克风有声音。
 *   2. 服务端帧数 —— 服务端回报它收到了多少帧。这是「音频真的传过去了」的
 *      唯一证据；客户端音量再大，socket 没发出去也白搭。
 *   3. 模型听到的拼音 —— KWS 解出来的部分 token。这是最有信息量的一行：
 *      如果它显示 n ǐ h ǎo x iǎo h ā 却没命中，是阈值/发音问题；一直空着，
 *      是音频没到或声音太小。
 *
 * 这里刻意不复用 mic.js：那套是为舞台的三种交互设计的，带按住说话、常听开关、
 * 打断。自检只要一件事——把麦克风原样接到一个只做唤醒的通道上。
 */

const $ = (id) => document.getElementById(id)
const stageId = new URLSearchParams(location.search).get('stage') || 'default'
const SAMPLE_RATE = 16000

let socket = null
let context = null
let node = null
let source = null
let stream = null
let running = false
let frames = 0
let pending = []
let pendingSamples = 0
let hitCount = 0

function log(text, kind = '') {
  const list = $('log')
  const row = document.createElement('li')
  row.className = kind
  row.textContent = `${new Date().toLocaleTimeString('zh-CN', { hour12: false })}  ${text}`
  list.prepend(row)
  while (list.childElementCount > 60) list.lastElementChild.remove()
  console.info('[wake-test]', text)
}

function setBar(id, level) {
  $(id).style.width = `${Math.min(100, Math.round(level * 220))}%`
}

function setVerdict(text, kind = '') {
  const node = $('verdict')
  node.textContent = text
  node.dataset.kind = kind
}

function browserOk() {
  return Boolean(navigator.mediaDevices?.getUserMedia) && typeof AudioWorkletNode !== 'undefined'
}

function checkEnvironment() {
  const secure = location.protocol === 'https:' || ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)
  const hint = $('browser-hint')
  if (!browserOk()) {
    hint.textContent = '这个浏览器不支持 AudioWorklet 录音（需要新版 Chrome / Edge / Firefox）。'
    hint.dataset.kind = 'bad'
    return false
  }
  if (!secure) {
    hint.textContent = `当前地址 ${location.host} 不是 localhost 也不是 HTTPS，浏览器会禁用麦克风。用 http://127.0.0.1:8000/wake-test 打开。`
    hint.dataset.kind = 'bad'
    return false
  }
  hint.textContent = ''
  hint.dataset.kind = ''
  return true
}

async function loadStages() {
  try {
    const data = await fetch('/admin/api/overview').then((r) => r.json())
    const select = $('stage')
    select.replaceChildren()
    for (const stage of data.stages || []) {
      const option = document.createElement('option')
      option.value = stage.id
      option.textContent = stage.name || stage.id
      if (stage.id === stageId) option.selected = true
      select.append(option)
    }
    select.onchange = () => {
      const url = new URL(location.href)
      url.searchParams.set('stage', select.value)
      location.href = url.toString()
    }
  } catch {
    /* the page still works with the default stage */
  }
}

/** Show what to shout before connecting, so the page is useful at a glance. */
async function loadExpected() {
  try {
    const config = await fetch(`/api/config?stage=${encodeURIComponent(stageId)}`).then((r) => r.json())
    const wake = config.voiceInput?.wake || {}
    if (!config.voiceInput?.enabled) {
      setVerdict('这个舞台没开语音输入：管理台 → 舞台 → 语音输入。', 'bad')
      return
    }
    if (!wake.enabled) {
      setVerdict('这个舞台没开语音唤醒：管理台 → 舞台 → 语音唤醒。', 'bad')
      return
    }
    renderKeywords(wake.keywords || [])
    if (!wake.ready || !wake.vadReady) {
      setVerdict('本机缺唤醒/VAD 模型：跑 tools/fetch_voice_models.py。', 'bad')
    }
  } catch {
    /* the socket's ready event carries the same information */
  }
}

function connect() {
  return new Promise((resolve, reject) => {
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
    const ws = new WebSocket(`${scheme}://${location.host}/ws/wake?stage=${encodeURIComponent(stageId)}`)
    ws.binaryType = 'arraybuffer'
    ws.onmessage = (event) => {
      try {
        handle(JSON.parse(event.data))
      } catch { /* ignore */ }
    }
    ws.onopen = () => {
      socket = ws
      resolve(ws)
    }
    ws.onerror = () => reject(new Error('连不上 /ws/wake'))
    ws.onclose = () => {
      socket = null
      if (running) log('服务端连接断开', 'bad')
      setBar('server-bar', 0)
      $('server-stat').textContent = '未连接'
    }
  })
}

function handle(data) {
  if (data.type === 'pong') return
  if (data.type !== 'wake') return
  switch (data.event) {
    case 'ready':
      $('kw-meta').textContent = `阈值 ${data.threshold} · 分数 ${data.score}`
      renderKeywords(data.keywords, data.expected)
      if (!data.ready) {
        setVerdict(`唤醒模型不可用：${data.error || '未知原因'}。跑 tools/fetch_voice_models.py 装模型。`, 'bad')
        log(`模型不可用：${data.error || '未知'}`, 'bad')
      } else {
        log(`已连接，唤醒词 ${data.keywords.join(' / ')}`)
      }
      break
    case 'meter':
      setBar('server-bar', data.level)
      $('server-stat').textContent =
        `收到 ${data.frames} 帧 · ${data.seconds}s · 峰值 ${data.peak} · 命中 ${data.hits}`
      $('hit-stat').textContent = `说话 ${data.attempts || 0} 次 · 命中 ${data.hits || 0} 次`
      break
    case 'tokens':
      $('pinyin').textContent = data.pinyin
      $('pinyin').dataset.state = 'live'
      log(`模型听到：${data.pinyin}`)
      break
    case 'hit':
      hitCount = data.count
      $('hit-stat').textContent = `说话 ${data.attempts || 0} 次 · 命中 ${hitCount} 次`
      $('hit-stat').dataset.state = 'hit'
      $('pinyin').dataset.state = 'hit'
      if (data.pinyin) $('pinyin').textContent = data.pinyin
      log(`✓ 唤醒命中「${data.text}」${data.pinyin ? `（听到：${data.pinyin}）` : ''}`, 'hit')
      setVerdict(`唤醒正常。第 ${hitCount} 次命中「${data.text}」。`, 'ok')
      break
    case 'miss':
      $('hit-stat').textContent = `说话 ${data.attempts} 次 · 命中 ${data.hits} 次`
      $('pinyin').dataset.state = ''
      log(`说了第 ${data.attempts} 次，没命中`, 'bad')
      setVerdict(
        `听清了声音，但没匹配上唤醒词（说了 ${data.attempts} 次，命中 ${data.hits} 次）。` +
          `照着上面的拼音读，或者到管理台把阈值调低一点。`,
        'bad',
      )
      break
    case 'reset':
      hitCount = 0
      frames = 0
      $('hit-stat').textContent = '说话 0 次 · 命中 0 次'
      $('hit-stat').dataset.state = ''
      $('pinyin').textContent = '—'
      $('pinyin').dataset.state = ''
      $('server-stat').textContent = '已清零'
      setBar('server-bar', 0)
      log('已清零')
      break
    default:
      break
  }
}

function renderKeywords(words, expected) {
  const list = $('keywords')
  list.replaceChildren()
  const pinyin = new Map((expected || []).map((item) => [item.word, item.tokens]))
  for (const word of words || []) {
    const item = document.createElement('li')
    item.textContent = word
    const tokens = pinyin.get(word)
    if (tokens && tokens.length) {
      // What the KWS model actually matches. Reading these aloud is the
      // fastest way to see whether it is a pronunciation problem.
      const sub = document.createElement('span')
      sub.className = 'kw-py'
      sub.textContent = tokens.join(' ')
      item.append(sub)
    } else if (tokens) {
      item.dataset.state = 'bad'
      item.title = '模型词表里没有这个读音，永远不会命中'
    }
    list.append(item)
  }
}

async function start() {
  if (!checkEnvironment()) return
  $('start').disabled = true
  hitCount = 0
  frames = 0
  pending = []
  pendingSamples = 0
  $('pinyin').textContent = '—'
  $('hit-stat').textContent = '说话 0 次 · 命中 0 次'
  setBar('server-bar', 0)
  setBar('local-bar', 0)

  try {
    await connect()
    log('已连接 /ws/wake')
  } catch (error) {
    $('start').disabled = false
    log(error.message, 'bad')
    setVerdict(error.message, 'bad')
    return
  }

  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    })
    const track = stream.getAudioTracks()[0]
    const settings = track?.getSettings?.() || {}
    log(`麦克风：${track?.label || '默认'} · ${settings.sampleRate || '?'}Hz · 回声消除 ${settings.echoCancellation ? '开' : '关'}`)
  } catch (error) {
    log(`打不开麦克风：${error.message}`, 'bad')
    setVerdict(`打不开麦克风：${error.message}`, 'bad')
    stop()
    return
  }

  try {
    context = new AudioContext({ sampleRate: SAMPLE_RATE })
    if (context.state === 'suspended') await context.resume()
    if (Math.abs(context.sampleRate - SAMPLE_RATE) > 1) {
      throw new Error(`浏览器给的是 ${context.sampleRate}Hz，唤醒模型需要 ${SAMPLE_RATE}Hz`)
    }
    await context.audioWorklet.addModule('/pcm-worklet.js')
    source = context.createMediaStreamSource(stream)
    node = new AudioWorkletNode(context, 'pcm-capture')
    node.port.onmessage = (event) => onAudio(event.data)
    source.connect(node)
    const sink = context.createGain()
    sink.gain.value = 0
    node.connect(sink)
    sink.connect(context.destination)
    log(`采集已开始：${context.sampleRate}Hz 单声道 PCM`)
  } catch (error) {
    log(`采集启动失败：${error.message}`, 'bad')
    setVerdict(`采集启动失败：${error.message}`, 'bad')
    stop()
    return
  }

  running = true
  $('start').disabled = true
  $('stop').disabled = false
  $('reset').disabled = false
  setVerdict('正在听。对着麦克风正常喊一次唤醒词。')
}

function onAudio(input) {
  if (!running) return
  const frame = new Int16Array(input.length)
  let peak = 0
  for (let i = 0; i < input.length; i += 1) {
    const value = Math.max(-1, Math.min(1, input[i]))
    peak = Math.max(peak, Math.abs(value))
    frame[i] = value < 0 ? value * 0x8000 : value * 0x7fff
  }
  setBar('local-bar', peak)
  $('local-stat').textContent = `峰值 ${peak.toFixed(3)} · ${frames} 帧已发送`

  pending.push(frame)
  pendingSamples += frame.length
  // ~64 ms per message, matching the stage's path.
  if (pendingSamples >= 1024 && socket?.readyState === WebSocket.OPEN) {
    const merged = new Int16Array(pendingSamples)
    let offset = 0
    for (const chunk of pending) {
      merged.set(chunk, offset)
      offset += chunk.length
    }
    pending = []
    pendingSamples = 0
    socket.send(merged.buffer)
    frames += 1
  }
}

function stop() {
  running = false
  $('start').disabled = false
  $('stop').disabled = true
  $('reset').disabled = true
  try { node?.port.close() } catch { /* already closed */ }
  node?.disconnect()
  source?.disconnect()
  node = null
  source = null
  if (context) {
    context.close().catch(() => {})
    context = null
  }
  stream?.getTracks().forEach((track) => track.stop())
  stream = null
  try { socket?.close() } catch { /* already closed */ }
  socket = null
  setBar('local-bar', 0)
  setBar('server-bar', 0)
  log('已停止')
}

$('start').onclick = start
$('stop').onclick = stop
$('reset').onclick = () => {
  frames = 0
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'reset' }))
}

loadStages()
loadExpected()
checkEnvironment()
log('页面就绪，点「开始测试」')
