/**
 * Cubism stage shared by both runtime entries.
 *
 * `index.js` (Cubism 3/4/5) and `legacy.js` (Cubism 2.1) only differ in which
 * engine build they import; everything below is identical, so the two entries
 * are three lines each and this file stays the single implementation.
 */
import { Application } from 'pixi.js'

/** Cubism ids are opaque handles; `getString().s` is the plain id string. */
function idString(id) {
  if (!id) return ''
  if (typeof id === 'string') return id
  const inner = typeof id.getString === 'function' ? id.getString() : null
  if (typeof inner === 'string') return inner
  if (inner && typeof inner.s === 'string') return inner.s
  return String(id)
}

export function createStage({ Live2DModel, MotionPriority }) {
  return class CubismStage {
    constructor(canvas) {
      this.canvas = canvas
      this.app = null
      this.model = null
      this.mapping = { expressions: {}, actions: {} }
      this.mouth = 0
      this.mouthTarget = 0
      // The engine drives LipSync itself while it owns the audio. Only write the
      // parameter from here when someone explicitly asks for manual control.
      this.manualMouth = false
      this.view = {}
      // Parameter overrides set from the motion lab. Kept as a map so a drag
      // only touches the one parameter the operator is holding, while motions
      // keep driving everything else.
      this._pins = new Map()
      this._partPins = new Map()
      this._cache = null
      this._partCache = null
      this._resize = null
      this._pointer = null
      this._pointerGone = null
      this._pointerBound = false
      this._focus = { x: 0, y: 0 }
      // B 组：待机节拍 / 打瞌睡。 Both are parameter overlays applied in
      // beforeModelUpdate so they survive motion, physics and lip sync.
      this._blink = { at: 0, closed: false }
      this._away = { weight: 0, target: 0 }
      // Bumped on every user-triggered action. A motion that was interrupted
      // still fires its onFinish later; without this the stale callback would
      // send the *new* motion back to idle mid-clip.
      this._actionSeq = 0
    }

    static isSupported() {
      try {
        const probe = document.createElement('canvas')
        return !!(probe.getContext('webgl2') || probe.getContext('webgl'))
      } catch {
        return false
      }
    }

    async load(url, { mapping, cover, view } = {}) {
      this.mapping = mapping || { expressions: {}, actions: {} }
      this.view = view || {}
      this.app = new Application()
      await this.app.init({
        canvas: this.canvas,
        backgroundAlpha: 0,
        resizeTo: this.canvas.parentElement || this.canvas,
        autoDensity: true,
        resolution: Math.min(2, window.devicePixelRatio || 1),
        preference: 'webgl',
        antialias: true,
      })

      this.model = await Live2DModel.from(url, { autoHitTest: false, autoFocus: false })
      // anchor at the top-left keeps the layout math below simple and exact:
      // a local point (x, y) lands at position + (x, y) * scale.
      this.model.anchor.set(0, 0)
      this.app.stage.addChild(this.model)
      this.layout()
      this.detectIdleGroup()

      // The engine saves/resets parameters around every update, so a value written
      // from the Pixi ticker is gone by the time the core model is updated. This
      // hook fires inside InternalModel.update(), right before coreModel.update(),
      // which is also the only place a manual parameter value survives motion,
      // physics and lip sync without fighting them frame by frame.
      this.model.internalModel.on('beforeModelUpdate', () => {
        this.applyMouth()
        this.applyPins()
        this.applyLife()
      })

      // Cubism motion files may name a Sound (Haru's TapBody does). The engine
      // plays it automatically, which doubles up with the TTS clip and breaks lip
      // sync. Stage audio is always the business's, so ignore motion sounds.
      const manager = this.model.internalModel.motionManager
      if (manager && typeof manager.getSoundFile === 'function') {
        manager.getSoundFile = () => undefined
      }

      this.app.ticker.add(() => this.tick())

      // Pixi's `resizeTo` updates the renderer but leaves our framing math
      // untouched, so a window resize would crop the model (the scale was
      // computed for the old box). Re-run layout whenever the element's box
      // changes: ResizeObserver also covers the panel becoming visible again.
      const host = this.canvas.parentElement || this.canvas
      if (typeof ResizeObserver === 'function') {
        this._resize = new ResizeObserver(() => this.resize())
        this._resize.observe(host)
      }

      this.setPointerTracking(true)

      return { name: url.split('/').filter(Boolean).slice(-2, -1)[0] || 'model', expressions: [], cover }
    }

    /**
     * The engine assumes the idle group is literally named "Idle". Models exported
     * from Cubism Editor often use "idle", "Idle_00" or a localised name, which
     * silently disables the idle loop. Pick whatever idle-ish group this model has.
     */
    detectIdleGroup() {
      const manager = this.model?.internalModel?.motionManager
      const groups = Object.keys(this.model?.internalModel?.settings?.motions || {})
      if (!manager || !groups.length) return
      const hit =
        groups.find((name) => name === 'Idle') ||
        groups.find((name) => /idle/i.test(name))
      if (hit) manager.groups.idle = hit
    }

    /**
     * Fit the model's drawable bounds into the canvas.
     *
     * Cubism models have no intrinsic pixel size: the moc3 canvas is often 2400x4500
     * units, so anything that assumes ~1 unit per pixel ends up zoomed into the torso.
     * `view` lets a stage override the framing:
     *   { fit: 'cover' | 'contain', zoom: 1.0, offsetX: 0, offsetY: 0 }
     */
    layout() {
      if (!this.model || !this.app) return
      const width = this.app.screen.width
      const height = this.app.screen.height
      if (!width || !height) return

      const bounds = this.model.bounds
      const boxWidth = bounds.width
      const boxHeight = bounds.height
      if (!boxWidth || !boxHeight) return

      const fit = this.view.fit === 'contain' ? Math.min : Math.max
      const zoom = this.view.zoom ?? 1
      const scale = fit(width / boxWidth, height / boxHeight) * zoom

      this.model.scale.set(scale)
      const offsetX = (this.view.offsetX ?? 0) * width
      const offsetY = (this.view.offsetY ?? 0) * height
      const alignX = (width - boxWidth * scale) / 2
      const alignY = this.view.fit === 'contain' ? (height - boxHeight * scale) / 2 : 0
      this.model.position.set(alignX - bounds.x * scale + offsetX, alignY - bounds.y * scale + offsetY)
    }

    resize() {
      if (!this.app || !this.canvas) return
      // clientWidth is 0 while the panel is hidden; laying out then would
      // divide by zero and leave the model at a nonsense scale.
      if (!this.canvas.clientWidth || !this.canvas.clientHeight) return
      this.app?.renderer.resize(this.canvas.clientWidth, this.canvas.clientHeight)
      this.layout()
    }

    /** Change framing at runtime: { fit, zoom, offsetX, offsetY }. */
    setView(view) {
      this.view = { ...this.view, ...(view || {}) }
      this.layout()
      return { ...this.view }
    }

    getView() {
      return { ...this.view }
    }

    stopSpeaking() {
      this.model?.stopSpeaking?.()
    }

    tick() {
      if (!this.model) return
      // ease toward the analyser level here; applyMouth() only writes the value
      this.mouth += (this.mouthTarget - this.mouth) * 0.35
    }

    applyMouth() {
      if (!this.manualMouth) return
      const core = this.model?.internalModel?.coreModel
      if (!core) return
      const ids = this.model.internalModel.motionManager?.lipSyncIds || ['ParamMouthOpenY']
      const table = this._parameterTable()
      for (const id of ids) {
        const row = table.byId.get(id)
        // Cubism 3/4 core needs the handle it registered; the Cubism 2 core
        // only exposes index/id setters.
        if (row && row.index >= 0 && typeof core.setParameterValueByIndex === 'function') {
          core.setParameterValueByIndex(row.index, this.mouth)
        } else if (row?.handle && typeof core.setParameterValueById === 'function') {
          core.setParameterValueById(row.handle, this.mouth)
        } else if (typeof core.setParamFloat === 'function') {
          core.setParamFloat(id, this.mouth)
        }
      }
    }

    setMouth(level) {
      this.manualMouth = true
      this.mouthTarget = Math.max(0, Math.min(1, level || 0))
    }

    /* ---------- parameter / part debug ---------- */

    /**
     * The model's parameter table, as the live core reports it.
     *
     * Cubism 3/4/5 exposes ids, ranges and defaults; Cubism 2.1 only supports
     * reading/writing by id, so there we fall back to the ids we were given
     * (the cdi3/metadata list) with a 0..1 range.
     */
    getParameters() {
      return this._parameterTable().rows.map(({ id, index, min, max, default: fallback }) => ({
        id, index, min, max, default: fallback,
      }))
    }

    /** Ids the caller knows about, used only for Cubism 2 enumeration. */
    setLegacyParameterIds(ids) {
      this._legacyParameterIds = Array.isArray(ids) ? ids.slice() : []
      this._cache = null
    }

    /**
     * id -> core handle/index for this model.
     *
     * The Cubism core compares ids by object identity, so a plain string passed
     * to `getParameterValueById` never matches a real parameter: it silently
     * creates a phantom slot and the value has no visible effect. Everything
     * here therefore goes through the index/handle the core itself reported.
     */
    _parameterTable() {
      const core = this.model?.internalModel?.coreModel
      if (!core) return { rows: [], byId: new Map() }
      if (this._cache?.core === core) return this._cache

      const rows = []
      const byId = new Map()
      if (typeof core.getParameterCount === 'function') {
        const count = core.getParameterCount()
        for (let index = 0; index < count; index += 1) {
          const handle = core.getParameterId(index)
          const id = idString(handle)
          if (!id) continue
          const row = {
            id,
            index,
            handle,
            min: core.getParameterMinimumValue(index),
            max: core.getParameterMaximumValue(index),
            default: core.getParameterDefaultValue(index),
          }
          rows.push(row)
          byId.set(id, row)
        }
      } else {
        // Cubism 2: no enumeration, only lookups by id string.
        for (const id of this._legacyParameterIds || []) {
          const row = { id, index: -1, handle: null, min: 0, max: 1, default: 0 }
          rows.push(row)
          byId.set(id, row)
        }
      }
      this._cache = { core, rows, byId }
      return this._cache
    }

    _partTable() {
      const core = this.model?.internalModel?.coreModel
      if (!core) return { rows: [], byId: new Map() }
      if (this._partCache?.core === core) return this._partCache
      const rows = []
      const byId = new Map()
      if (typeof core.getPartCount === 'function') {
        const count = core.getPartCount()
        for (let index = 0; index < count; index += 1) {
          const handle = core.getPartId(index)
          const id = idString(handle)
          if (!id) continue
          const row = { id, index, handle }
          rows.push(row)
          byId.set(id, row)
        }
      }
      this._partCache = { core, rows, byId }
      return this._partCache
    }

    getParameterValue(id) {
      const core = this.model?.internalModel?.coreModel
      if (!core || !id) return 0
      const row = this._parameterTable().byId.get(id)
      if (row && row.index >= 0 && typeof core.getParameterValueByIndex === 'function') {
        return core.getParameterValueByIndex(row.index)
      }
      if (typeof core.getParamFloat === 'function') {
        return core.getParamFloat(id)
      }
      return 0
    }

    /**
     * Hold a parameter at `value` until it is released.
     *
     * Writing straight to the core model from an event handler would be erased
     * by the next update: the engine re-saves and re-applies every parameter
     * each frame. Pinning instead re-applies the value in beforeModelUpdate.
     */
    pinParameter(id, value) {
      if (!id) return false
      const core = this.model?.internalModel?.coreModel
      if (!core) return false
      this._pins.set(id, Number(value) || 0)
      this.applyPins()
      return true
    }

    unpinParameter(id) {
      const had = this._pins.delete(id)
      if (had) this.applyPins()
      return had
    }

    getPinnedParameters() {
      return Object.fromEntries(this._pins)
    }

    pinPart(id, opacity) {
      if (!id) return false
      const core = this.model?.internalModel?.coreModel
      if (!core) return false
      this._partPins.set(id, Math.max(0, Math.min(1, Number(opacity) || 0)))
      this.applyPins()
      return true
    }

    unpinPart(id) {
      const had = this._partPins.delete(id)
      if (had) this.applyPins()
      return had
    }

    getPinnedParts() {
      return Object.fromEntries(this._partPins)
    }

    getPartOpacity(id) {
      const core = this.model?.internalModel?.coreModel
      if (!core || !id) return 1
      const row = this._partTable().byId.get(id)
      if (row && typeof core.getPartOpacityByIndex === 'function') {
        return core.getPartOpacityByIndex(row.index)
      }
      if (typeof core.getPartsOpacity === 'function') {
        return core.getPartsOpacity(id)
      }
      return 1
    }

    clearPins() {
      this._pins.clear()
      this._partPins.clear()
    }

    applyPins() {
      const core = this.model?.internalModel?.coreModel
      if (!core) return
      const table = this._parameterTable()
      const parts = this._partTable()
      for (const [id, value] of this._pins) {
        const row = table.byId.get(id)
        if (row && row.index >= 0 && typeof core.setParameterValueByIndex === 'function') {
          core.setParameterValueByIndex(row.index, value)
        } else if (row?.handle && typeof core.setParameterValueById === 'function') {
          core.setParameterValueById(row.handle, value)
        } else if (typeof core.setParamFloat === 'function') {
          core.setParamFloat(id, value)
        }
      }
      for (const [id, value] of this._partPins) {
        const row = parts.byId.get(id)
        if (row && typeof core.setPartOpacityByIndex === 'function') {
          core.setPartOpacityByIndex(row.index, value)
        } else if (row?.handle && typeof core.setPartOpacityById === 'function') {
          core.setPartOpacityById(row.handle, value)
        } else if (typeof core.setPartsOpacity === 'function') {
          core.setPartsOpacity(id, value)
        }
      }
    }

    async setExpression(id) {
      if (!this.model) return false
      if (!id) {
        this.model.internalModel?.motionManager?.expressionManager?.resetExpression()
        return true
      }
      const resolved = this.mapping.expressions?.[id] || id
      try {
        return await this.model.expression(resolved)
      } catch {
        return false
      }
    }

    async act(action, strength = 1) {
      if (!this.model || !action) return false
      // A mapping value may pin one motion: "TapBody#2". Without an index the
      // engine picks a random motion from the group, so "nod" and "shake" would
      // both play whatever TapBody happens to contain.
      const target = String(this.mapping.actions?.[action] || action)
      const [group, rawIndex] = target.split('#')
      const index = rawIndex === undefined ? undefined : Number(rawIndex)
      const mine = ++this._actionSeq
      try {
        // Motion files frequently ship with `Loop: true` (every Haru motion does).
        // A looping nod never ends, so the model would be stuck mid-motion instead
        // of returning to Idle. Force one-shot playback; the engine then resumes
        // the idle group by itself when the clip finishes.
        //
        // FORCE, not NORMAL: the engine rejects a NORMAL motion while another
        // NORMAL one is playing, so clicking 挥手 then 抱臂 used to do nothing.
        // A viewer pressing a button expects the new clip immediately.
        const started = await this.model.motion(group, index, MotionPriority.FORCE, {
          loop: false,
          onFinish: () => {
            if (mine === this._actionSeq) this.restoreIdle()
          },
        })
        return started
      } catch {
        return false
      }
    }

    /**
     * Force the model back to its idle group.
     *
     * The engine does this by itself when a motion ends, but only if the idle
     * group name matches what it expects and nothing else holds the state. Doing
     * it explicitly means a one-shot action always settles, whatever the model's
     * motion metadata says.
     */
    restoreIdle() {
      const manager = this.model?.internalModel?.motionManager
      const group = manager?.groups?.idle
      if (!manager || !group) return
      const definitions = manager.definitions?.[group]
      if (!definitions?.length) return
      // If the engine already picked an idle motion, leave it alone.
      if (manager.state.currentGroup === group) return
      // Also clear a stale one-shot: with loop:false the engine keeps
      // currentGroup pointing at the finished clip, which blocks IDLE priority
      // ("another motion is playing"). Stopping first makes the return to idle
      // deterministic instead of relying on engine internals.
      manager.state.currentGroup = undefined
      manager.state.currentIndex = undefined
      manager.state.currentPriority = MotionPriority.NONE
      void manager.startRandomMotion(group, MotionPriority.IDLE)
    }

    /** B1: close the eyes for one blink. Idempotent; repeated calls restart it. */
    blink() {
      if (!this.model) return
      this._blink = { at: performance.now(), closed: false }
    }

    /**
     * B1/B3: doze off (eyes closed, head down, slow breath) or wake up.
     *
     * Cubism has no built-in "away" pose, so this is a small parameter overlay
     * eased in `applyLife()`. It deliberately does not touch the motion manager:
     * a nod that was playing still finishes normally.
     */
    setAway(on) {
      this._away.target = on ? 1 : 0
    }

    get away() {
      return this._away.target > 0
    }

    applyLife() {
      const core = this.model?.internalModel?.coreModel
      if (!core) return
      const table = this._parameterTable()
      const set = (id, value) => {
        const row = table.byId.get(id)
        if (!row) return
        if (row.index >= 0 && typeof core.setParameterValueByIndex === 'function') {
          core.setParameterValueByIndex(row.index, value)
        } else if (row.handle && typeof core.setParameterValueById === 'function') {
          core.setParameterValueById(row.handle, value)
        } else if (typeof core.setParamFloat === 'function') {
          core.setParamFloat(id, value)
        }
      }

      // Blink: 70ms close, 60ms hold, 110ms open. Written after the engine's
      // eye-blink driver so the value is what is actually drawn.
      const now = performance.now()
      const elapsed = now - this._blink.at
      let eyeOpen = 1
      if (elapsed >= 0 && elapsed < 70) eyeOpen = 1 - elapsed / 70
      else if (elapsed >= 70 && elapsed < 130) eyeOpen = 0
      else if (elapsed >= 130 && elapsed < 240) eyeOpen = (elapsed - 130) / 110
      if (eyeOpen < 1) {
        set('ParamEyeLOpen', eyeOpen)
        set('ParamEyeROpen', eyeOpen)
      }

      // Dozing eases over ~700ms and overrides the head a little; eyes stay shut.
      const step = 0.06
      if (this._away.weight < this._away.target) this._away.weight = Math.min(this._away.target, this._away.weight + step)
      else if (this._away.weight > this._away.target) this._away.weight = Math.max(this._away.target, this._away.weight - step)
      const weight = this._away.weight
      if (weight <= 0) return
      set('ParamEyeLOpen', 0)
      set('ParamEyeROpen', 0)
      set('ParamAngleX', 0)
      set('ParamAngleY', -8 * weight)
      set('ParamAngleZ', 6 * weight)
      set('ParamBodyAngleX', 0)
    }

    /**
     * Play a clip through the engine so it owns the audio element, the analyser
     * and therefore the LipSync group in the model3.json. Doing our own
     * Audio + AnalyserNode meant the engine had no `currentAudio`, so its
     * lipsync branch never ran and the mouth stayed shut.
     */
    async speak(url, { expression, onStart, onEnd, onFail } = {}) {
      if (!this.model) return false
      try {
        const started = await this.model.speak(url, {
          expression: expression || undefined,
          resetExpression: false,
          onFinish: onEnd,
          onError: onFail,
        })
        if (started) onStart?.()
        return started
      } catch {
        onFail?.()
        return false
      }
    }

    /** Current lipsync value (0-1) the engine is feeding into the model. */
    get level() {
      const manager = this.model?.internalModel?.motionManager
      if (!manager?.currentAudio) return 0
      try {
        return Math.min(1, Math.max(0, manager.mouthSync()))
      } catch {
        return 0
      }
    }

    lookAt(x, y) {
      if (!this.model) return
      const nx = Math.max(-1, Math.min(1, Number(x) || 0))
      // +1 is "up": the engine multiplies this by 30deg on ParamAngleY.
      const ny = Math.max(-1, Math.min(1, Number(y) || 0))
      this._focus = { x: nx, y: ny }

      // Do NOT use model.focus() here. It converts world coordinates back into
      // model space and then feeds atan2's direction into the controller, which
      // flattens the amplitude and rotates the axis (mouse up made her look down,
      // and a pointer near the top edge barely moved her). The controller itself
      // already takes normalized -1..1, which is exactly what we have.
      const controller = this.model.internalModel?.focusController
      if (typeof controller?.focus === 'function') {
        controller.focus(nx, ny)
        return
      }
      if (!this.app) return
      this.model.focus(
        (nx * 0.5 + 0.5) * this.app.screen.width,
        (-ny * 0.5 + 0.5) * this.app.screen.height,
      )
    }

    /** Point the head/eyes at a client-space position. `null` recentres. */
    pointAt(clientX, clientY) {
      if (!this.model || !this.canvas || !this._pointerBound) return
      if (clientX === null) {
        this.lookAt(0, 0)
        return
      }
      const rect = this.canvas.getBoundingClientRect()
      if (!rect.width || !rect.height) return
      const nx = ((clientX - rect.left) / rect.width) * 2 - 1
      // Canvas y grows downward, the controller's y grows upward.
      const ny = 1 - ((clientY - rect.top) / rect.height) * 2
      // Damp so the head turns pleasantly instead of snapping to the edges.
      this.lookAt(nx * 0.6, ny * 0.6)
    }

    /**
     * Mount/unmount the pointer listener at runtime.
     *
     * The admin motion lab needs this to prove whether tracking is on without
     * reloading the model; a stage may also want to pin her gaze while a
     * business clip plays.
     */
    setPointerTracking(on) {
      const next = Boolean(on)
      this.pointerTracking = next
      if (!this.model) {
        this._pointerBound = false
        return next
      }
      if (next === this._pointerBound) return next

      if (next) {
        // Follow the pointer over the whole window, not just the canvas: the
        // page's overlays sit on top of it, and canvas-local events would stop
        // firing as soon as the cursor crossed them.
        this._pointer = this._pointer || ((event) => this.pointAt(event.clientX, event.clientY))
        this._pointerGone = this._pointerGone || (() => this.pointAt(null, null))
        window.addEventListener('pointermove', this._pointer)
        document.addEventListener('pointerleave', this._pointerGone)
      } else {
        if (this._pointer) window.removeEventListener('pointermove', this._pointer)
        if (this._pointerGone) document.removeEventListener('pointerleave', this._pointerGone)
        this.lookAt(0, 0)
      }
      this._pointerBound = next
      return next
    }

    get pointerEnabled() {
      return this._pointerBound
    }

    getFocus() {
      return { ...this._focus }
    }

    /** Live state for the admin motion lab. */
    getState() {
      const manager = this.model?.internalModel?.motionManager
      const state = manager?.state
      return {
        motion: state
          ? { group: state.currentGroup ?? null, index: state.currentIndex ?? null }
          : null,
        idleGroup: manager?.groups?.idle ?? null,
        focus: { ...this._focus },
        pointer: this._pointerBound,
      }
    }

    destroy() {
      this.setPointerTracking(false)
      this._resize?.disconnect()
      this._resize = null
      this._pointer = null
      this._pointerGone = null
      this.model?.destroy()
      this.app?.destroy(true, { children: true })
      this.model = null
      this.app = null
    }
  }
}
