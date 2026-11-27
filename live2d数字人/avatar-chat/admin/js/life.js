/* 生命感: idle beats, proactive lines, presence, mood, and attention. */

import { $, api, el, pill, toast } from './core.js'
import { statTile } from './knowledge.js'
import { EXPRESSION_LABELS } from './labels.js'
import { modelById } from './lookups.js'
import { field, input, select } from './modal.js'
import { currentView, data } from './state.js'
const LIFE_TABS = [
  ['idle', '待机'],
  ['proactive', '主动'],
  ['presence', '存在'],
  ['mood', '情绪'],
  ['attention', '视线'],
]

const BEAT_KINDS = [
  ['gaze', '看某个方向'],
  ['expression', '换表情'],
  ['motion', '播动作'],
  ['blink', '眨眼'],
  ['away', '打瞌睡 / 醒来'],
]

const LIFE_EVENTS = [
  ['task.completed', '任务完成'],
  ['task.failed', '任务失败'],
  ['presence.enter', '人回来了'],
  ['idle.nudge', '久坐提醒'],
  ['custom', '自定义'],
]

let lifeStageId = 'default'

let lifeTab = 'idle'

let lifeCache = null

let lifePoll = null

async function renderLife() {
  const host = $('view-life')
  if (!host) return
  if (lifePoll) {
    clearInterval(lifePoll)
    lifePoll = null
  }
  host.replaceChildren(el('div', { class: 'empty', text: '加载中…' }))
  const stages = data?.stages || []
  if (!stages.length) {
    host.replaceChildren(el('div', { class: 'empty', text: '先建一个舞台，再配置生命感。' }))
    return
  }
  if (!stages.some((stage) => stage.id === lifeStageId)) lifeStageId = stages[0].id
  try {
    lifeCache = await api(`/admin/api/life?stage=${encodeURIComponent(lifeStageId)}`)
  } catch (error) {
    host.replaceChildren(el('div', { class: 'empty', text: `加载失败：${error.message}` }))
    return
  }
  renderLifePage(host)
}

function renderLifePage(host) {
  const stages = data?.stages || []
  const cfg = lifeCache.config
  const state = lifeCache.state || {}
  host.replaceChildren()

  const stageSelect = select('life-stage', stages.map((s) => [s.id, s.name || s.id]), lifeStageId)
  stageSelect.addEventListener('change', () => {
    lifeStageId = stageSelect.value
    renderLife()
  })

  const enabled = el('input', { type: 'checkbox', name: 'life-enabled', checked: cfg.enabled !== false ? 'checked' : null })
  enabled.addEventListener('change', () => saveLife({ enabled: enabled.checked }))

  const head = el('div', { class: 'life-head' }, [
    el('div', { class: 'life-head-main' }, [
      el('div', { class: 'life-head-title' }, [
        el('strong', { text: '角色生命感' }),
        el('span', { class: 'hint', text: '不打扰是默认值：待机节拍默认开，主动说话默认关。' }),
      ]),
      el('label', { class: 'check life-master' }, [
        enabled,
        el('span', { text: '启用生命感' }),
      ]),
    ]),
    el('div', { class: 'life-head-side' }, [
      field('舞台', stageSelect),
    ]),
  ])

  const stats = el('div', { class: 'stat-row' }, [
    statTile('页面', lifeCache.runtime?.pages ?? 0),
    statTile('心情', Number(state.mood?.valence ?? 0).toFixed(2)),
    statTile('精力', Number(state.mood?.energy ?? 0).toFixed(2)),
    statTile('亲近', Number(state.mood?.affinity ?? 0).toFixed(2)),
  ])

  const tabs = el('div', { class: 'life-tabs' })
  for (const [id, label] of LIFE_TABS) {
    tabs.append(el('button', {
      class: `life-tab${lifeTab === id ? ' active' : ''}`,
      text: label,
      'aria-selected': String(lifeTab === id),
      role: 'tab',
      onclick: () => {
        lifeTab = id
        renderLifePage(host)
      },
    }))
  }
  tabs.setAttribute('role', 'tablist')

  const body = el('div', { class: 'life-body' })
  if (lifeTab === 'idle') body.append(lifeIdlePanel(cfg))
  else if (lifeTab === 'proactive') body.append(lifeProactivePanel(cfg))
  else if (lifeTab === 'presence') body.append(lifePresencePanel(cfg))
  else if (lifeTab === 'mood') body.append(lifeMoodPanel(cfg))
  else body.append(lifeAttentionPanel(cfg))

  host.append(head, stats, tabs, body, lifeStatePanel(state))

  if (lifePoll) clearInterval(lifePoll)
  lifePoll = window.setInterval(async () => {
    if (currentView !== 'life') {
      clearInterval(lifePoll)
      lifePoll = null
      return
    }
    try {
      const fresh = await api(`/admin/api/life?stage=${encodeURIComponent(lifeStageId)}`)
      lifeCache = fresh
      const panel = $('life-state-panel')
      if (panel) panel.replaceWith(lifeStatePanel(fresh.state))
    } catch { /* a poll failure must not clear the page */ }
  }, 4000)
}

function lifeToggle(name, label, checked, hint) {
  const box = el('input', { type: 'checkbox', name, checked: checked ? 'checked' : null })
  return {
    node: field(label, el('label', { class: 'check' }, [box, el('span', { text: hint || '' })])),
    box,
  }
}

function lifeIdlePanel(cfg) {
  const idle = cfg.idle || {}
  const host = el('div', {})
  const enabled = lifeToggle('idle-enabled', '待机节拍', idle.enabled !== false, '无人说话时按节奏张望、换表情或眨眼')
  const meanGap = input('idle-mean', String(idle.meanGapMs ?? 26000))
  const minGap = input('idle-min', String(idle.minGapMs ?? 9000))
  const quiet = input('idle-quiet', String(idle.quietAfterSpeechMs ?? 6000))
  const away = input('idle-away', String(idle.awayAfterMs ?? 300000))

  const beatRows = el('div', { class: 'life-beats' })
  const beats = [...(idle.beats || [])]
  const model = modelById(data.stages.find((s) => s.id === lifeStageId)?.modelId)
  const targets = beatTargetOptions(model)
  const drawBeats = () => {
    beatRows.replaceChildren()
    if (!beats.length) {
      beatRows.append(el('div', { class: 'empty', text: '没有节拍。加一个，或者用「推荐配置」。' }))
      return
    }
    beats.forEach((beat, index) => {
      const kind = select(`beat-kind-${index}`, BEAT_KINDS, beat.kind || 'gaze')
      const target = select(`beat-target-${index}`, targets[beat.kind] || targets.gaze, beatTargetValue(beat))
      kind.addEventListener('change', () => {
        beats[index].kind = kind.value
        beats[index].target = beatDefaultTarget(kind.value, targets[kind.value] || [])
        drawBeats()
      })
      target.addEventListener('change', () => {
        beats[index].target = beat.kind === 'gaze'
          ? target.value.split(',').map(Number)
          : target.value || null
      })
      const weight = input(`beat-weight-${index}`, String(beat.weight ?? 1), { type: 'number', min: '0.1', step: '0.1' })
      weight.addEventListener('change', () => { beats[index].weight = Number(weight.value) || 1 })
      const gap = input(`beat-gap-${index}`, String(beat.minGapMs ?? 18000), { type: 'number', min: '0', step: '1000' })
      gap.addEventListener('change', () => { beats[index].minGapMs = Number(gap.value) || 0 })
      const hold = input(`beat-hold-${index}`, String(beat.holdMs ?? 1400), { type: 'number', min: '0', step: '100' })
      hold.addEventListener('change', () => { beats[index].holdMs = Number(hold.value) || 0 })
      const on = el('input', { type: 'checkbox', name: `beat-on-${index}`, checked: beat.enabled === false ? null : 'checked' })
      on.addEventListener('change', () => { beats[index].enabled = on.checked })
      const valid = beatValid(beat, model)
      beatRows.append(el('div', { class: `life-beat${valid ? '' : ' invalid'}` }, [
        el('div', { class: 'life-beat-main' }, [
          kind,
          target,
          el('span', { class: 'life-beat-label', text: beat.id || `beat-${index + 1}` }),
        ]),
        el('div', { class: 'life-beat-nums' }, [
          el('label', {}, [el('span', { text: '权重' }), weight]),
          el('label', {}, [el('span', { text: '冷却 ms' }), gap]),
          el('label', {}, [el('span', { text: '保持 ms' }), hold]),
          el('label', { class: 'check' }, [on, el('span', { text: '启用' })]),
        ]),
        el('div', { class: 'life-beat-actions' }, [
          valid ? pill('可用', 'ok') : pill('模型没有', 'warn'),
          el('button', {
            class: 'btn tiny danger',
            text: '删除',
            onclick: () => {
              beats.splice(index, 1)
              drawBeats()
            },
          }),
        ]),
      ]))
    })
  }
  drawBeats()

  const addBeat = el('button', {
    class: 'btn tiny',
    text: '+ 加节拍',
    onclick: () => {
      beats.push({
        id: `beat-${Date.now().toString(36)}`,
        kind: 'gaze',
        target: [-0.5, 0.1],
        weight: 1,
        holdMs: 1400,
        minGapMs: 18000,
        enabled: true,
      })
      drawBeats()
    },
  })
  const recommend = el('button', {
    class: 'btn tiny',
    text: '用推荐配置',
    onclick: () => {
      beats.splice(0, beats.length, ...recommendedBeats(model))
      drawBeats()
      toast('已填入推荐节拍，记得保存')
    },
  })

  host.append(
    el('div', { class: 'life-grid' }, [
      enabled.node,
      field('平均间隔（毫秒）', meanGap, '大多数节拍落在这个间隔附近；偶尔会更久。'),
      field('最短间隔（毫秒）', minGap, '再短的间隔也不会触发，防止抽动。'),
      field('说完后安静（毫秒）', quiet, '她刚说完话时先不动，避免抢戏。'),
      field('多久后打瞌睡（毫秒）', away, '无人交互超过这个时间闭眼低头。'),
    ]),
    el('div', { class: 'life-section' }, [
      el('div', { class: 'life-section-head' }, [
        el('h3', { class: 'section-title', text: '节拍' }),
        el('div', { class: 'card-actions' }, [recommend, addBeat]),
      ]),
      beatRows,
    ]),
    lifeSaveBar(() => ({
      idle: {
        enabled: enabled.box.checked,
        meanGapMs: Number(meanGap.value) || 26000,
        minGapMs: Number(minGap.value) || 9000,
        quietAfterSpeechMs: Number(quiet.value) || 0,
        awayAfterMs: Number(away.value) || 300000,
        beats: beats.map((beat) => ({
          ...beat,
          weight: Number(beat.weight) || 1,
          holdMs: Number(beat.holdMs) || 0,
          minGapMs: Number(beat.minGapMs) || 0,
        })),
      },
    })),
  )
  return host
}

function lifeProactivePanel(cfg) {
  const proactive = cfg.proactive || {}
  const host = el('div', {})
  const enabled = lifeToggle('pro-enabled', '主动说话', proactive.enabled === true, '任务完成、久坐、到点提醒时才开口')
  const cap = input('pro-cap', String(proactive.hourlyCap ?? 4), { type: 'number', min: '0', step: '1' })
  const gap = input('pro-gap', String(proactive.minGapMs ?? 60000), { type: 'number', min: '0', step: '1000' })
  const wait = input('pro-wait', String(proactive.maxWaitMs ?? 8000), { type: 'number', min: '0', step: '500' })
  const active = input('pro-active', String(proactive.userActiveWindowMs ?? 15000), { type: 'number', min: '0', step: '1000' })
  const quietStart = input('pro-quiet-start', proactive.quietHours?.start || '22:30')
  const quietEnd = input('pro-quiet-end', proactive.quietHours?.end || '08:00')
  const nudge = proactive.idleNudge || {}
  const nudgeOn = el('input', { type: 'checkbox', name: 'pro-nudge', checked: nudge.enabled === false ? null : 'checked' })
  const nudgeAfter = input('pro-nudge-after', String(nudge.afterMinutes ?? 45), { type: 'number', min: '1', step: '1' })
  const nudgeGap = input('pro-nudge-gap', String(nudge.minGapMs ?? 2700000), { type: 'number', min: '0', step: '60000' })
  const nudgeText = input('pro-nudge-text', nudge.template || '坐久啦，起来喝口水、活动一下吧。')

  const templates = proactive.templates || {}
  const templateInputs = {}
  const templateRows = el('div', { class: 'life-grid' })
  for (const [event, label] of LIFE_EVENTS) {
    if (event === 'idle.nudge') continue
    const value = input(`pro-tpl-${event}`, templates[event] || '')
    templateInputs[event] = value
    templateRows.append(field(label, value, '可用占位符：{title} {step} {text}'))
  }

  const testEvent = select('pro-test-event', LIFE_EVENTS, 'task.completed')
  const testTitle = input('pro-test-title', '周报')
  const testResult = el('div', { class: 'life-test-result', text: '还没测试。' })
  const testBtn = el('button', {
    class: 'btn tiny',
    text: '预演（不发声）',
    onclick: async () => {
      try {
        const result = await api(`/admin/api/life/test?stage=${encodeURIComponent(lifeStageId)}`, {
          method: 'POST',
          body: JSON.stringify({
            event: testEvent.value,
            payload: { title: testTitle.value, step: '登录', text: testTitle.value },
            dryRun: true,
          }),
        })
        testResult.textContent = `${result.ok ? '会播报' : '会被拦下'}（${result.reason}）：${result.text || '（空）'}`
        testResult.dataset.state = result.ok ? 'ok' : 'warn'
      } catch (error) {
        testResult.textContent = `测试失败：${error.message}`
        testResult.dataset.state = 'bad'
      }
    },
  })
  const sendBtn = el('button', {
    class: 'btn tiny primary',
    text: '真播一次',
    onclick: async () => {
      try {
        const result = await api(`/admin/api/life/test?stage=${encodeURIComponent(lifeStageId)}`, {
          method: 'POST',
          body: JSON.stringify({
            event: testEvent.value,
            payload: { title: testTitle.value, step: '登录', text: testTitle.value },
            dryRun: false,
          }),
        })
        toast(result.ok ? `已入队：${result.text}` : `未播报：${result.reason}`)
      } catch (error) {
        toast(error.message)
      }
    },
  })

  host.append(
    el('div', { class: 'life-grid' }, [
      enabled.node,
      field('每小时上限', cap, '超过后丢弃，并在事件记录里写明原因。'),
      field('同类最小间隔（毫秒）', gap, '同一个事件类型的冷却。'),
      field('忙时最多等（毫秒）', wait, '她在说话时最多等这么久，仍忙就丢弃，绝不插队。'),
      field('用户活跃窗口（毫秒）', active, '刚打字/说话后这段时间内不主动打扰。'),
      field('勿扰开始', quietStart),
      field('勿扰结束', quietEnd),
    ]),
    el('div', { class: 'life-section' }, [
      el('h3', { class: 'section-title', text: '久坐提醒' }),
      el('div', { class: 'life-grid' }, [
        field('久坐提醒', el('label', { class: 'check' }, [nudgeOn, el('span', { text: '无对话一段时间后提醒' })])),
        field('多久没说话（分钟）', nudgeAfter),
        field('提醒冷却（毫秒）', nudgeGap),
        field('提醒话术', nudgeText),
      ]),
    ]),
    el('div', { class: 'life-section' }, [
      el('h3', { class: 'section-title', text: '话术模板' }),
      templateRows,
    ]),
    el('div', { class: 'life-section' }, [
      el('h3', { class: 'section-title', text: '试一下' }),
      el('div', { class: 'life-grid' }, [
        field('事件', testEvent),
        field('标题 / 内容', testTitle),
      ]),
      el('div', { class: 'card-actions' }, [testBtn, sendBtn]),
      testResult,
    ]),
    lifeSaveBar(() => ({
      proactive: {
        enabled: enabled.box.checked,
        hourlyCap: Number(cap.value) || 0,
        minGapMs: Number(gap.value) || 0,
        maxWaitMs: Number(wait.value) || 0,
        userActiveWindowMs: Number(active.value) || 0,
        quietHours: { start: quietStart.value, end: quietEnd.value },
        idleNudge: {
          ...nudge,
          enabled: nudgeOn.checked,
          afterMinutes: Number(nudgeAfter.value) || 45,
          minGapMs: Number(nudgeGap.value) || 0,
          template: nudgeText.value,
        },
        templates: Object.fromEntries(
          Object.entries(templateInputs).map(([event, node]) => [event, node.value])
        ),
      },
    })),
  )
  return host
}

function lifePresencePanel(cfg) {
  const presence = cfg.presence || {}
  const host = el('div', {})
  const enabled = lifeToggle('pres-enabled', '存在感知', presence.enabled === true, '默认关闭；摄像头只在浏览器本地推理')
  const source = select('pres-source', [
    ['off', '关闭'],
    ['activity', '用户活动（不用摄像头）'],
    ['camera', '摄像头（本地检测）'],
  ], presence.source || 'off')
  const enter = input('pres-enter', String(presence.enterDelayMs ?? 1200), { type: 'number', min: '0', step: '100' })
  const leave = input('pres-leave', String(presence.leaveDelayMs ?? 30000), { type: 'number', min: '0', step: '1000' })
  const doze = input('pres-doze', String(presence.dozeAfterMs ?? 300000), { type: 'number', min: '0', step: '1000' })
  const greet = input('pres-greet', String(presence.greetAfterMs ?? 600000), { type: 'number', min: '0', step: '1000' })
  const confidence = input('pres-confidence', String(presence.camera?.minConfidence ?? 0.55), { type: 'number', min: '0', max: '1', step: '0.05' })

  host.append(
    el('div', { class: 'life-grid' }, [
      enabled.node,
      field('来源', source, '「用户活动」只用心跳，不申请摄像头权限。'),
      field('进入去抖（毫秒）', enter),
      field('离开判定（毫秒）', leave),
      field('多久打瞌睡（毫秒）', doze),
      field('离开多久才问候（毫秒）', greet),
      field('人脸置信度', confidence, '仅摄像头模式使用。'),
    ]),
    el('p', { class: 'hint', text: '隐私：摄像头帧不离开浏览器，不上传、不保存；关闭开关会立即停止视频轨道。' }),
    lifeSaveBar(() => ({
      presence: {
        enabled: enabled.box.checked,
        source: source.value,
        enterDelayMs: Number(enter.value) || 0,
        leaveDelayMs: Number(leave.value) || 0,
        dozeAfterMs: Number(doze.value) || 0,
        greetAfterMs: Number(greet.value) || 0,
        camera: { ...(presence.camera || {}), minConfidence: Number(confidence.value) || 0.55 },
      },
    })),
  )
  return host
}

function lifeMoodPanel(cfg) {
  const mood = cfg.mood || {}
  const baseline = mood.baseline || {}
  const host = el('div', {})
  const enabled = lifeToggle('mood-enabled', '情绪状态', mood.enabled === true, '只影响语气、表情和节拍，不影响事实与权限')
  const valence = input('mood-valence', String(baseline.valence ?? 0.15), { type: 'number', min: '-1', max: '1', step: '0.05' })
  const energy = input('mood-energy', String(baseline.energy ?? 0.6), { type: 'number', min: '0', max: '1', step: '0.05' })
  const affinity = input('mood-affinity', String(baseline.affinity ?? 0.2), { type: 'number', min: '0', max: '1', step: '0.05' })
  const decay = input('mood-decay', String(mood.decayHours ?? 12), { type: 'number', min: '1', step: '1' })
  const reset = el('button', {
    class: 'btn tiny danger',
    text: '重置为基线',
    onclick: async () => {
      if (!confirm('把心情/精力/亲近感重置为基线？对话历史不会删除。')) return
      try {
        await api(`/admin/api/life/reset?stage=${encodeURIComponent(lifeStageId)}`, { method: 'POST' })
        toast('已重置')
        renderLife()
      } catch (error) {
        toast(error.message)
      }
    },
  })

  host.append(
    el('div', { class: 'life-grid' }, [
      enabled.node,
      field('基线心情（-1..1）', valence),
      field('基线精力（0..1）', energy),
      field('基线亲近感（0..1）', affinity),
      field('衰减半程（小时）', decay),
    ]),
    el('p', { class: 'hint', text: '状态存 var/life-state.json。负面情绪只轻微影响亲近感，不惩罚用户。' }),
    el('div', { class: 'card-actions' }, [reset]),
    lifeSaveBar(() => ({
      mood: {
        enabled: enabled.box.checked,
        baseline: {
          valence: Number(valence.value) || 0,
          energy: Number(energy.value) || 0,
          affinity: Number(affinity.value) || 0,
        },
        decayHours: Number(decay.value) || 12,
      },
    })),
  )
  return host
}

function lifeAttentionPanel(cfg) {
  const attention = cfg.attention || {}
  const host = el('div', {})
  const enabled = lifeToggle('att-enabled', '视线注意', attention.enabled !== false, '说话看人、有人看人、没人回待机')
  const gain = input('att-gain', String(attention.gain ?? 0.85), { type: 'number', min: '0', max: '1', step: '0.05' })
  const dead = input('att-dead', String(attention.deadZone ?? 0.08), { type: 'number', min: '0', max: '0.5', step: '0.01' })
  const hold = input('att-hold', String(attention.holdMs ?? 2200), { type: 'number', min: '0', step: '100' })
  const away = input('att-away', String(attention.lookAwayMs ?? 12000), { type: 'number', min: '0', step: '1000' })
  const yaw = input('att-yaw', String(attention.maxYaw ?? 0.9), { type: 'number', min: '0', max: '1', step: '0.05' })

  host.append(
    el('div', { class: 'life-grid' }, [
      enabled.node,
      field('跟随强度', gain),
      field('死区', dead, '小于这个变化不移动，避免微抖。'),
      field('目标保持（毫秒）', hold),
      field('多久移开一次（毫秒）', away, '一直死盯会不自然；到点短暂看旁边。'),
      field('最大偏航', yaw),
    ]),
    el('p', { class: 'hint', text: '优先级：说话看人 > 存在感知到的人 > 鼠标 > 待机漫游 > 打瞌睡。' }),
    lifeSaveBar(() => ({
      attention: {
        enabled: enabled.box.checked,
        gain: Number(gain.value) || 0,
        deadZone: Number(dead.value) || 0,
        holdMs: Number(hold.value) || 0,
        lookAwayMs: Number(away.value) || 0,
        maxYaw: Number(yaw.value) || 0,
      },
    })),
  )
  return host
}

function lifeSaveBar(build) {
  return el('div', { class: 'life-save' }, [
    el('button', {
      class: 'btn primary',
      text: '保存',
      onclick: async () => {
        try {
          const result = await api(`/admin/api/life?stage=${encodeURIComponent(lifeStageId)}`, {
            method: 'PATCH',
            body: JSON.stringify({ config: build() }),
          })
          lifeCache = { ...lifeCache, config: result.config, state: result.state }
          toast('生命感配置已保存')
          renderLife()
        } catch (error) {
          toast(error.message)
        }
      },
    }),
    el('span', { class: 'hint', text: '保存后舞台刷新即生效；不影响正在播放的台词。' }),
  ])
}

function lifeStatePanel(state) {
  const events = [...(state.events || [])].reverse().slice(0, 12)
  const presence = state.presence || {}
  const panel = el('div', { class: 'life-section life-state', id: 'life-state-panel' }, [
    el('div', { class: 'life-section-head' }, [
      el('h3', { class: 'section-title', text: '运行状态' }),
      el('span', { class: 'hint', text: `存在：${presence.present ? '有人' : '无人'} · 来源 ${presence.source || '—'}` }),
    ]),
  ])
  if (!events.length) {
    panel.append(el('div', { class: 'empty', text: '还没有主动事件。可以在「主动」页预演一条。' }))
    return panel
  }
  const list = el('div', { class: 'life-events' })
  for (const item of events) {
    list.append(el('div', { class: 'life-event' }, [
      el('span', { class: 'life-event-time', text: new Date(item.at * 1000).toLocaleTimeString('zh-CN', { hour12: false }) }),
      pill(item.event || '?', item.ok ? 'ok' : 'warn'),
      el('span', { class: 'life-event-reason', text: item.reason || '' }),
      el('span', { class: 'life-event-text', text: item.text || '' }),
    ]))
  }
  panel.append(list)
  return panel
}

function beatTargetOptions(model) {
  const motions = (model?.motions || []).filter((m) => m.id)
  const expressions = model?.expressions || []
  return {
    gaze: [
      ['-0.55,0.15', '看左上'],
      ['0.55,0.12', '看右上'],
      ['0,0', '看正前'],
      ['0,-0.4', '低头'],
      ['-0.9,0', '看左'],
      ['0.9,0', '看右'],
    ],
    expression: [
      ['', '— 不换 —'],
      ...Object.entries(EXPRESSION_LABELS),
      ...expressions.filter((item) => !EXPRESSION_LABELS[item.id]).map((item) => [item.id, item.label || item.id]),
    ],
    motion: [
      ['', '— 不播 —'],
      ...motions.map((item) => [item.id, `${item.label || item.id}${item.idle ? '（待机）' : ''}`]),
    ],
    blink: [['', '眨眼']],
    away: [['true', '打瞌睡'], ['false', '醒来']],
  }
}

function beatTargetValue(beat) {
  if (beat.kind === 'gaze' && Array.isArray(beat.target)) return beat.target.join(',')
  if (beat.kind === 'away') return beat.target === false ? 'false' : 'true'
  return beat.target == null ? '' : String(beat.target)
}

function beatDefaultTarget(kind, options) {
  if (kind === 'gaze') return [-0.5, 0.1]
  if (kind === 'away') return true
  return options?.[1]?.[0] ?? null
}

function beatValid(beat, model) {
  if (!beat || beat.kind === 'blink' || beat.kind === 'gaze') return true
  if (beat.kind === 'away') return true
  if (beat.kind === 'motion') {
    return (model?.motions || []).some((item) => item.id === beat.target)
  }
  if (beat.kind === 'expression') {
    const words = new Set(Object.keys(EXPRESSION_LABELS))
    for (const key of Object.keys(model?.mapping?.expressions || {})) words.add(key)
    for (const item of model?.expressions || []) words.add(item.id)
    return words.has(String(beat.target))
  }
  return false
}

function recommendedBeats(model) {
  const beats = [
    {
      id: 'glance-left', kind: 'gaze', target: [-0.55, 0.15], weight: 3,
      holdMs: 1400, minGapMs: 18000, enabled: true,
    },
    {
      id: 'glance-right', kind: 'gaze', target: [0.55, 0.12], weight: 3,
      holdMs: 1400, minGapMs: 18000, enabled: true,
    },
    {
      id: 'soft-blink', kind: 'blink', target: null, weight: 2,
      holdMs: 0, minGapMs: 12000, enabled: true,
    },
  ]
  const smile = (model?.expressions || []).find((item) => item.id === 'smile')
  if (smile || (model?.mapping?.expressions || {}).smile) {
    beats.push({
      id: 'small-smile', kind: 'expression', target: 'smile', weight: 2,
      holdMs: 2200, minGapMs: 45000, enabled: true,
    })
  }
  return beats
}

async function saveLife(patch) {
  try {
    const result = await api(`/admin/api/life?stage=${encodeURIComponent(lifeStageId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ config: patch }),
    })
    lifeCache = { ...lifeCache, config: result.config, state: result.state }
    toast('已保存')
    renderLife()
  } catch (error) {
    toast(error.message)
  }
}

export { BEAT_KINDS, LIFE_EVENTS, LIFE_TABS, beatDefaultTarget, beatTargetOptions, beatTargetValue, beatValid, lifeAttentionPanel, lifeCache, lifeIdlePanel, lifeMoodPanel, lifePoll, lifePresencePanel, lifeProactivePanel, lifeSaveBar, lifeStageId, lifeStatePanel, lifeTab, lifeToggle, recommendedBeats, renderLife, renderLifePage, saveLife }
