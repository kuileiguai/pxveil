/**
 * B 组：页面侧的生命感导演。
 *
 * 服务端决定「该不该主动说话」，这里负责「看起来是不是活的」：
 * 待机节拍、视线优先级、眨眼、打瞌睡、活动心跳、本地存在检测。
 *
 * 刻意不做的事：不碰 utterance 队列，不改渲染器内部参数（除非渲染器自己
 * 暴露了 blink / setAway），所有动作都走 Player 已有的公开方法。
 */

const clamp = (value, low, high) => Math.min(high, Math.max(low, value))

const DEFAULTS = {
  idle: {
    enabled: true,
    meanGapMs: 26000,
    minGapMs: 9000,
    quietAfterSpeechMs: 6000,
    awayAfterMs: 300000,
    beats: [],
  },
  proactive: { enabled: false },
  presence: { enabled: false, source: 'off', enterDelayMs: 1200, leaveDelayMs: 30000 },
  attention: {
    enabled: true,
    gain: 0.85,
    deadZone: 0.08,
    holdMs: 2200,
    lookAwayMs: 12000,
    maxYaw: 0.9,
  },
  mood: { enabled: false },
}

function merge(base, patch) {
  const out = { ...base }
  for (const [key, value] of Object.entries(patch || {})) {
    out[key] = value && typeof value === 'object' && !Array.isArray(value) && base[key] && typeof base[key] === 'object'
      ? merge(base[key], value)
      : value
  }
  return out
}

/** Exponential gap: most beats land near the mean, occasionally a long quiet. */
function nextGap(meanGapMs, minGapMs) {
  const u = Math.max(0.0001, Math.random())
  return clamp(-Math.log(u) * meanGapMs, minGapMs, meanGapMs * 4)
}

function prefersReducedMotion() {
  try {
    return matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    return false
  }
}

/* ---------- idle beats ---------- */

class IdleDirector {
  constructor(life) {
    this.life = life
    this.cfg = life.config.idle
    this.awake = true
    this.dozing = false
    this.lastActivityAt = Date.now()
    this.lastSpeechAt = 0
    this.nextAt = 0
    this.lastFired = new Map()
    this.holding = null
    this.timer = null
    this.schedule(true)
  }

  get paused() {
    return document.visibilityState !== 'visible' || this.life.speaking
  }

  activity() {
    this.lastActivityAt = Date.now()
    if (this.dozing) this.wake()
  }

  wake() {
    this.dozing = false
    this.life.player?.setAway?.(false)
    this.life.player?.blink?.()
  }

  schedule(first = false) {
    const now = Date.now()
    const wait = first ? 4000 + Math.random() * 6000 : nextGap(this.cfg.meanGapMs, this.cfg.minGapMs)
    this.nextAt = now + wait
  }

  speech(on) {
    if (on) {
      this.life.speaking = true
      return
    }
    this.life.speaking = false
    this.lastSpeechAt = Date.now()
    this.schedule()
  }

  tick() {
    const now = Date.now()
    const cfg = this.cfg
    if (!this.life.enabled || !cfg.enabled) return
    if (this.paused) return

    if (!this.dozing && now - this.lastActivityAt >= cfg.awayAfterMs) {
      this.dozing = true
      this.life.player?.setAway?.(true)
      return
    }
    if (this.dozing) return
    if (this.holding) return
    if (now - this.lastSpeechAt < cfg.quietAfterSpeechMs) return
    if (now < this.nextAt) return

    const beat = this.pick(now)
    if (!beat) {
      this.schedule()
      return
    }
    this.fire(beat, now)
  }

  pick(now) {
    const beats = (this.cfg.beats || []).filter((beat) => {
      if (!beat || beat.enabled === false) return false
      if (!this.can(beat)) return false
      const last = this.lastFired.get(beat.id) || 0
      return now - last >= Number(beat.minGapMs || 0)
    })
    if (!beats.length) return null
    const total = beats.reduce((sum, beat) => sum + Math.max(0.1, Number(beat.weight) || 1), 0)
    let roll = Math.random() * total
    for (const beat of beats) {
      roll -= Math.max(0.1, Number(beat.weight) || 1)
      if (roll <= 0) return beat
    }
    return beats[beats.length - 1]
  }

  can(beat) {
    const player = this.life.player
    if (!player) return false
    if (beat.kind === 'gaze') return typeof player.lookAt === 'function'
    if (beat.kind === 'blink') return typeof player.blink === 'function'
    if (beat.kind === 'motion') {
      const target = String(beat.target || '')
      if (!target) return false
      const motions = this.life.info?.motions || []
      return motions.some((item) => item.id === target || item.word === target)
    }
    if (beat.kind === 'expression') {
      const target = String(beat.target || '')
      if (!target) return false
      const words = new Set(this.life.info?.expressions || [])
      for (const key of Object.keys(this.life.info?.character?.mapping?.expressions || {})) words.add(key)
      for (const item of this.life.info?.character?.expressions || []) words.add(item.id)
      return words.has(target)
    }
    if (beat.kind === 'away') return typeof player.setAway === 'function'
    return false
  }

  fire(beat, now) {
    const player = this.life.player
    const hold = Math.max(0, Number(beat.holdMs) || 0)
    this.lastFired.set(beat.id, now)
    this.holding = beat

    const release = () => {
      if (this.holding !== beat) return
      this.holding = null
      if (beat.kind === 'gaze') player?.lookAt?.(0, 0)
      else if (beat.kind === 'expression') player?.setExpression?.(null)
      this.schedule()
    }

    try {
      if (beat.kind === 'gaze') {
        const target = Array.isArray(beat.target) ? beat.target : [0, 0]
        player.lookAt(Number(target[0]) || 0, Number(target[1]) || 0)
      } else if (beat.kind === 'blink') {
        player.blink?.()
      } else if (beat.kind === 'motion') {
        player.act?.(String(beat.target))
      } else if (beat.kind === 'expression') {
        player.setExpression?.(String(beat.target))
      } else if (beat.kind === 'away') {
        player.setAway?.(beat.target !== false)
      }
    } catch {
      this.holding = null
      this.schedule()
      return
    }

    if (hold > 0) this.timer = window.setTimeout(release, hold)
    else release()
  }

  dispose() {
    if (this.timer) clearTimeout(this.timer)
    this.timer = null
  }
}

/* ---------- attention ---------- */

class AttentionController {
  constructor(life) {
    this.life = life
    this.cfg = life.config.attention
    this.target = { x: 0, y: 0 }
    this.current = { x: 0, y: 0 }
    this.pointer = null
    this.pointerAt = 0
    this.lastAwayAt = 0
    this.awayUntil = 0
    this.timer = null
    this.bound = false
    if (this.cfg.enabled) this.start()
  }

  start() {
    if (this.bound) return
    this.bound = true
    this.life.player?.setPointerTracking?.(false)
    this.onMove = (event) => {
      this.pointer = { x: event.clientX, y: event.clientY }
      this.pointerAt = Date.now()
      this.life.activity('pointer')
    }
    this.onLeave = () => {
      this.pointer = null
      this.pointerAt = Date.now()
    }
    window.addEventListener('pointermove', this.onMove, { passive: true })
    document.addEventListener('pointerleave', this.onLeave)
    this.timer = window.setInterval(() => this.tick(), 60)
  }

  tick() {
    if (!this.cfg.enabled || !this.life.enabled) return
    if (this.life.idle?.holding?.kind === 'gaze') return
    const now = Date.now()
    let target = { x: 0, y: 0 }
    let force = false

    if (this.life.speaking) {
      target = { x: 0, y: 0 }
      force = true
    } else if (this.life.presence?.present && this.life.presence.x != null) {
      target = { x: clamp((Number(this.life.presence.x) - 0.5) * 2, -1, 1) * this.cfg.maxYaw, y: 0 }
    } else if (this.pointer) {
      const rect = this.life.canvas?.getBoundingClientRect?.()
      if (rect && rect.width && rect.height) {
        const x = ((this.pointer.x - rect.left) / rect.width) * 2 - 1
        const y = 1 - ((this.pointer.y - rect.top) / rect.height) * 2
        target = { x: clamp(x * this.cfg.gain, -this.cfg.maxYaw, this.cfg.maxYaw), y: clamp(y * this.cfg.gain, -1, 1) }
      }
    } else if (now - this.pointerAt > this.cfg.lookAwayMs && now > this.awayUntil) {
      // Nobody is pointing at her: glance aside briefly, then come back.
      this.lastAwayAt = now
      this.awayUntil = now + 1600
      target = { x: Math.random() < 0.5 ? -0.45 : 0.45, y: -0.08 }
      force = true
    }

    if (!force && Math.abs(target.x - this.current.x) < this.cfg.deadZone && Math.abs(target.y - this.current.y) < this.cfg.deadZone) {
      return
    }
    const ease = prefersReducedMotion() ? 1 : 0.16
    this.current.x += (target.x - this.current.x) * ease
    this.current.y += (target.y - this.current.y) * ease
    if (Math.abs(target.x - this.current.x) < 0.005) this.current.x = target.x
    if (Math.abs(target.y - this.current.y) < 0.005) this.current.y = target.y
    this.life.player?.lookAt?.(this.current.x, this.current.y)
  }

  dispose() {
    if (this.timer) clearInterval(this.timer)
    this.timer = null
    if (!this.bound) return
    this.bound = false
    window.removeEventListener('pointermove', this.onMove)
    document.removeEventListener('pointerleave', this.onLeave)
    this.life.player?.setPointerTracking?.(true)
  }
}

/* ---------- presence ---------- */

class PresenceReporter {
  constructor(life) {
    this.life = life
    this.cfg = life.config.presence
    this.stream = null
    this.video = null
    this.canvas = null
    this.timer = null
    this.present = false
    this.lastMotionAt = 0
    this.lastFrame = null
    this.detector = null
    this.mode = 'off'
    this.error = ''
    if (this.cfg.enabled && this.cfg.source === 'camera') this.startCamera()
  }

  async startCamera() {
    if (!navigator.mediaDevices?.getUserMedia) {
      this.error = '浏览器不支持摄像头'
      this.report(false, 'camera')
      return
    }
    try {
      const constraints = {
        audio: false,
        video: this.cfg.camera?.deviceId
          ? { deviceId: { exact: this.cfg.camera.deviceId }, width: 320, height: 240 }
          : { width: 320, height: 240, facingMode: 'user' },
      }
      this.stream = await navigator.mediaDevices.getUserMedia(constraints)
      this.video = document.createElement('video')
      this.video.srcObject = this.stream
      this.video.muted = true
      this.video.playsInline = true
      await this.video.play().catch(() => {})
      this.canvas = document.createElement('canvas')
      this.canvas.width = 64
      this.canvas.height = 48
      this.ctx = this.canvas.getContext('2d', { willReadFrequently: true })
      this.detector = 'FaceDetector' in window ? new window.FaceDetector({ fastMode: true, maxDetectedFaces: 4 }) : null
      this.mode = this.detector ? 'face' : 'motion'
      this.timer = window.setInterval(() => this.sample(), this.detector ? 400 : 500)
    } catch (error) {
      this.error = error?.message || String(error)
      this.report(false, 'camera')
    }
  }

  async sample() {
    if (!this.video || this.video.readyState < 2) return
    const now = Date.now()
    let present = this.present
    let x = this.life.presence?.x ?? null

    if (this.detector) {
      try {
        const faces = await this.detector.detect(this.video)
        present = faces.length > 0
        if (present) {
          const best = faces
            .map((face) => {
              const box = face.boundingBox
              return { box, area: box.width * box.height }
            })
            .sort((a, b) => b.area - a.area)[0]
          const width = this.video.videoWidth || 320
          x = clamp((best.box.x + best.box.width / 2) / width, 0, 1)
        }
      } catch {
        present = false
      }
    } else {
      this.ctx.drawImage(this.video, 0, 0, this.canvas.width, this.canvas.height)
      const frame = this.ctx.getImageData(0, 0, this.canvas.width, this.canvas.height).data
      if (this.lastFrame) {
        let changed = 0
        for (let i = 0; i < frame.length; i += 4) {
          if (Math.abs(frame[i] - this.lastFrame[i]) > 22) changed += 1
        }
        const ratio = changed / (frame.length / 4)
        if (ratio > 0.015) this.lastMotionAt = now
      }
      this.lastFrame = frame
      present = now - this.lastMotionAt < Number(this.cfg.leaveDelayMs || 30000)
      x = null
    }

    if (present !== this.present) {
      this.present = present
      this.report(present, this.mode === 'face' ? 'camera' : 'camera-motion', x)
    } else if (present && x != null && Math.abs((this.life.presence?.x ?? 0) - x) > 0.08) {
      this.report(true, 'camera', x)
    }
  }

  report(present, source, x = null) {
    this.life.setPresence(present, source, x)
  }

  dispose() {
    if (this.timer) clearInterval(this.timer)
    this.timer = null
    this.stream?.getTracks?.().forEach((track) => track.stop())
    this.stream = null
    this.video = null
    this.canvas = null
    this.detector = null
  }
}

/* ---------- controller ---------- */

export function createLife({ stageId, info, send, canvas }) {
  const life = {
    stageId,
    info,
    canvas,
    player: null,
    enabled: true,
    speaking: false,
    presence: { present: false, x: null, source: 'unknown' },
    lastHeartbeat: 0,
    config: merge(DEFAULTS, info?.life?.config || {}),
    send,
  }

  life.setPlayer = (player) => {
    life.player = player
    if (life.attention) life.attention.dispose()
    life.attention = new AttentionController(life)
  }

  life.updateInfo = (next) => {
    life.info = next
    const wasEnabled = life.enabled
    life.config = merge(DEFAULTS, next?.life?.config || {})
    life.enabled = life.config.enabled !== false
    if (life.idle) {
      life.idle.cfg = life.config.idle
      if (!wasEnabled && life.enabled) life.idle.schedule()
    }
    if (life.attention) {
      life.attention.cfg = life.config.attention
      if (life.config.attention.enabled) life.attention.start()
      else life.attention.dispose()
    }
  }

  life.activity = (kind = 'pointer') => {
    life.idle?.activity()
    const now = Date.now()
    if (now - life.lastHeartbeat < 15000) return
    life.lastHeartbeat = now
    life.send?.({ type: 'activity', kind })
  }

  life.onSpeechStart = () => life.idle?.speech(true)
  life.onSpeechEnd = () => life.idle?.speech(false)

  life.setPresence = (present, source = 'camera', x = null) => {
    life.presence = { present, source, x }
    if (present) life.idle?.activity()
    life.send?.({ type: 'presence', present, source, x })
  }

  life.setAway = (on) => {
    if (on) life.idle.dozing = true
    else life.idle?.wake()
    life.player?.setAway?.(Boolean(on))
  }

  life.idle = new IdleDirector(life)
  life.attention = new AttentionController(life)
  life.presenceReporter = new PresenceReporter(life)
  life.timer = window.setInterval(() => life.idle?.tick(), 1000)

  const onVisible = () => {
    if (document.visibilityState === 'visible') life.activity('visible')
  }
  const onKey = () => life.activity('keyboard')
  const onPointer = () => life.activity('pointer')
  document.addEventListener('visibilitychange', onVisible)
  window.addEventListener('keydown', onKey, { passive: true })
  window.addEventListener('pointerdown', onPointer, { passive: true })

  life.dispose = () => {
    if (life.timer) clearInterval(life.timer)
    life.idle?.dispose()
    life.attention?.dispose()
    life.presenceReporter?.dispose()
    document.removeEventListener('visibilitychange', onVisible)
    window.removeEventListener('keydown', onKey)
    window.removeEventListener('pointerdown', onPointer)
  }

  life.getState = () => ({
    enabled: life.enabled,
    speaking: life.speaking,
    dozing: Boolean(life.idle?.dozing),
    holding: life.idle?.holding?.id || null,
    nextInMs: Math.max(0, (life.idle?.nextAt || 0) - Date.now()),
    presence: life.presence,
    camera: life.presenceReporter?.mode || 'off',
    cameraError: life.presenceReporter?.error || '',
  })

  return life
}
