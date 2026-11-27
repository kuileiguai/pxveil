/* 舞台: one business scenario per stage (model, voice, reply source). */

import { $, api, el, pill, toast } from './core.js'
import { ACTION_LABELS, EMOTION_LABELS, EXPRESSION_LABELS, REPLY_LABELS } from './labels.js'
import { modelById, providerById, providersOf, voiceById } from './lookups.js'
import { field, formValues, input, openModal, select } from './modal.js'
import { data } from './state.js'
function renderStages() {
  const host = $('view-stages')
  host.replaceChildren()
  if (!data.stages.length) {
    host.append(el('div', { class: 'empty', text: '还没有舞台。点右上角新建一个。' }))
    return
  }
  const grid = el('div', { class: 'grid' })
  for (const stage of data.stages) {
    const model = modelById(stage.modelId)
    const voice = voiceById(stage.voiceId)
    const card = el('div', { class: 'card' }, [
      el('div', { class: 'card-head' }, [
        el('strong', { text: stage.name || stage.id }),
        stage.id === 'default' ? pill('默认') : null,
      ]),
      el('div', { class: 'card-meta' }, [
        el('span', { text: `模型：${model ? model.name : '未绑定'}` }),
        el('span', { text: `音色：${voice ? voice.name : '默认'}` }),
        el('span', { text: `回复：${REPLY_LABELS[stage.replySource] || stage.replySource}` }),
      ]),
      el('div', { class: 'card-actions' }, [
        el('button', { class: 'btn tiny', text: '编辑', onclick: () => editStage(stage) }),
        el('a', { class: 'btn tiny', href: `/?stage=${encodeURIComponent(stage.id)}`, target: '_blank', text: '打开舞台 ↗' }),
        stage.id !== 'default'
          ? el('button', { class: 'btn tiny danger', text: '删除', onclick: () => removeStage(stage) })
          : null,
      ]),
    ])
    grid.append(card)
  }
  host.append(grid)
}

function stageForm(stage) {
  const models = [['', '— 未绑定 —'], ...(data.models || []).map((m) => [m.id, `${m.name}（${m.format}）`])]
  const voices = [['', '— 默认 —'], ...(data.voices || []).map((v) => {
    const provider = providerById(v.providerId)
    return [v.id, `${v.name}（${provider?.name || v.providerId || '—'}）`]
  })]
  const llms = [['', '— 未绑定 —'], ...providersOf('llm').map((l) => [l.id, `${l.name} · ${l.model || ''}`])]
  const asrs = [['', '— 未绑定 —'], ...providersOf('asr').map((a) => [a.id, `${a.name} · ${a.model || a.vendorLabel || ''}`])]
  const voiceCfg = stage?.voice || {}
  const wakeCfg = voiceCfg.wake || {}
  const vadCfg = voiceCfg.vad || {}
  const fillerCfg = voiceCfg.filler || {}
  const emotionCfg = voiceCfg.emotion || {}
  const speakerCfg = voiceCfg.speaker || {}
  const translateCfg = voiceCfg.translate || {}
  const host = el('div', {}, [
    field('名称', input('name', stage?.name || '')),
    field('模型', select('modelId', models, stage?.modelId || '')),
    field('音色', select('voiceId', voices, stage?.voiceId || '')),
    field('回复源', select('replySource', [['rules', '本地规则'], ['llm', '大模型'], ['script', '业务给定']], stage?.replySource || 'rules'),
      '业务给定：只有外部 POST utterance 才会说话，规则/大模型只影响网页对话。'),
    field('大模型供应商', select('llmProviderId', llms, stage?.llmProviderId || stage?.llmId || '')),
    el('h3', { class: 'form-section', text: '语音输入' }),
    field('识别供应商', select('asrProviderId', asrs, stage?.asrProviderId || ''),
      '没绑就无法用麦克风说话，打字对话不受影响。'),
    field('识别语言', input('voiceLanguage', voiceCfg.language || 'zh', { placeholder: 'zh / en / 留空自动' }),
      '百炼支持 zh、en、ja 等；留空由模型自动判断。'),
    field('热词', input('voiceHotwords', (voiceCfg.hotwords || []).join('，')),
      '用逗号分隔。专有名词写进来，识别更准；同时会作为大模型上下文提示。'),
    field('语音对话', el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'voiceEnabled', checked: voiceCfg.enabled ? 'checked' : null }),
      el('span', { text: '舞台页显示麦克风按钮' }),
    ])),
    field('打断', el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'voiceBargeIn', checked: voiceCfg.bargeIn === false ? null : 'checked' }),
      el('span', { text: '说话时检测到人声就停下' }),
    ])),
    el('h3', { class: 'form-section', text: '语音唤醒（本地常听）' }),
    field('语音唤醒', el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'wakeEnabled', checked: wakeCfg.enabled ? 'checked' : null }),
      el('span', { text: '舞台页显示「语音唤醒」开关，喊名字即可对话' }),
    ]), data.voiceRuntime?.wakeReady
      ? '唤醒词和断句都在本机跑，不上传音频；只有切出来的那一段才送去做识别。'
      : '⚠ 本机还没装唤醒/VAD 模型，开启后会自动退回按住说话。装法见 docs/VOICE.md。'),
    field('唤醒词', input('wakeKeywords', (wakeCfg.keywords || []).join('，'), { placeholder: '你好小哈，小哈小哈' }),
      '用逗号分隔，中文短语。四字词比两字词更不容易误唤醒。'),
    field('唤醒灵敏度', input('wakeThreshold', String(wakeCfg.threshold ?? 0.25)),
      '0–1，越小越容易唤醒但误唤醒也越多。默认 0.25，吵的环境调到 0.35。'),
    field('免唤醒时长（秒）', input('wakeConversationSeconds', String(wakeCfg.conversationSeconds ?? 20)),
      '唤醒后这段时间内可以直接接着说，不用再喊名字；超时回到待机。'),
    el('h3', { class: 'form-section', text: '断句（本地 VAD）' }),
    field('静音判停（毫秒）', input('vadMinSilenceMs', String(vadCfg.minSilenceMs ?? 600)),
      '停顿多久算说完。太小会把一句话切成两半，太大则回答慢。'),
    field('最短语音（毫秒）', input('vadMinSpeechMs', String(vadCfg.minSpeechMs ?? 200)),
      '短于这个时长的声音当成噪声，不触发识别。'),
    field('单段上限（毫秒）', input('vadMaxSpeechMs', String(vadCfg.maxSpeechMs ?? 15000)),
      '一直说不停时的兜底切分。百炼单次建议 1 分钟以内。'),
    el('h3', { class: 'form-section', text: '垫场响应（A8）' }),
    field('垫场响应', el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'fillerEnabled', checked: fillerCfg.enabled === false ? null : 'checked' }),
      el('span', { text: '慢任务空窗先开口，不冷场' }),
    ]), '首句迟迟不出来时先播一句垫场 + 思考动作，答案好了再接上。'),
    field('触发延迟（毫秒）', input('fillerDelayMs', String(fillerCfg.delayMs ?? 800)),
      '超过这个时间还没开口才垫场。快问快答不会触发。'),
    field('垫场短语', input('fillerPhrases', (fillerCfg.phrases || []).join('，')),
      '用逗号分隔，随机挑一句。提前合成缓存，0 延迟播放。'),
    field('思考动作', select('fillerThinkingAction',
      [['', '— 不做动作 —'], ...Object.entries(ACTION_LABELS)],
      fillerCfg.thinkingAction ?? 'tilt'),
      '语义映射里的动作词，垫场时播一次。'),
    field('冷却（毫秒）', input('fillerCooldownMs', String(fillerCfg.cooldownMs ?? 8000)),
      '这段时间内不重复垫场，避免连环「稍等」。'),
    el('h3', { class: 'form-section', text: '情绪感知（A7）' }),
    field('情绪感知', el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'emotionEnabled', checked: emotionCfg.enabled ? 'checked' : null }),
      el('span', { text: '识别用户情绪，语气放缓、先安抚' }),
    ]), '文本侧标注：同一次大模型调用顺带判断情绪，零额外延迟。'),
    ...Object.entries(EMOTION_LABELS).map(([key, label]) =>
      field(`用户「${label}」时`, select(`emotionMap_${key}`,
        [['', '— 不变 —'], ...Object.entries(EXPRESSION_LABELS)],
        (emotionCfg.mapping || {})[key] || ''))),
    el('h3', { class: 'form-section', text: '说话人区分（A5）' }),
    field('说话人区分', el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'speakerEnabled', checked: speakerCfg.enabled ? 'checked' : null }),
      el('span', { text: '本地声纹比对，区分谁在说话' }),
    ]), data.voiceRuntime?.speakerReady
      ? '声纹注册与比对都在本机完成，不出机。到「声纹」页注册主人。'
      : '⚠ 本机还没装声纹模型，开启后不生效。装法见 docs/VOICE.md。'),
    field('仅响应主人', el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'speakerOwnerOnly', checked: speakerCfg.ownerOnly ? 'checked' : null }),
      el('span', { text: '操控类指令只认主人的声纹' }),
    ]), '防误操控。问答仍可对所有人开放。'),
    field('声纹阈值', input('speakerThreshold', String(speakerCfg.threshold ?? 0.6)),
      '0–1，越高越严格（越不容易认成主人）。'),
    el('h3', { class: 'form-section', text: '多语翻译（A10）' }),
    field('多语翻译', el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'translateEnabled', checked: translateCfg.enabled ? 'checked' : null }),
      el('span', { text: '外语自动识别，译文播报' }),
    ]), '前台接待外宾：识别语种 → 翻译 → 走 utterance 队列播报。'),
    field('自动语种识别', el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'translateAutoDetect', checked: translateCfg.autoDetect === false ? null : 'checked' }),
      el('span', { text: '由 ASR / 翻译引擎判断语种' }),
    ])),
    field('目标语言', input('translateTargetLanguage', translateCfg.targetLanguage || 'zh', { placeholder: 'zh / en / ja' }),
      '译文播报用的语言。'),
    field('翻译引擎', select('translateProviderId', llms, translateCfg.providerId || ''),
      '先复用 OpenAI 兼容大模型做翻译；专用翻译供应商后续接入。'),
    field('人设', input('persona', stage?.persona || '')),
    field('问候语', input('greeting', stage?.greeting || '')),
    field('快捷问题', input('suggestions', (stage?.suggestions || []).join('，')),
      '用逗号分隔，显示在输入框下方。留空则不显示。'),
    field('镜头预设', select('cameraPreset',
      [['full', '全身'], ['half', '半身'], ['close', '特写'], ['custom', '自定义']],
      stage?.camera?.preset || 'full')),
    field('镜头缩放', input('cameraZoom', String(stage?.camera?.zoom ?? 1)),
      '1 为默认，大于 1 拉近。'),
    field('字幕字号', input('subtitleSize', String(stage?.subtitle?.size ?? 17))),
    field('知识库', el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'knowledgeEnabled', checked: stage?.knowledgeEnabled === false ? null : 'checked' }),
      el('span', { text: '回答前检索知识库' }),
    ])),
    field('互动规则', el('label', { class: 'check' }, [
      el('input', { type: 'checkbox', name: 'rulesEnabled', checked: stage?.rulesEnabled === false ? null : 'checked' }),
      el('span', { text: '关键词规则优先于大模型' }),
    ])),
  ])
  return host
}

function newStage() {
  const body = stageForm(null)
  openModal('新舞台', body, async () => {
    await api('/admin/api/stages', { method: 'POST', body: JSON.stringify(stagePayload(body)) })
    await refresh()
    toast('舞台已创建')
  })
}

function editStage(stage) {
  const body = stageForm(stage)
  openModal(`编辑 ${stage.name || stage.id}`, body, async () => {
    await api(`/admin/api/stages/${stage.id}`, { method: 'PATCH', body: JSON.stringify(stagePayload(body, stage)) })
    await refresh()
    toast('已保存')
  })
}

/** Flat form fields -> the nested shape the stage record expects. */

function stagePayload(body, existing) {
  const values = formValues(body)
  const suggestions = String(values.suggestions || '')
    .split(/[,，]/)
    .map((item) => item.trim())
    .filter(Boolean)
  const camera = {
    ...(existing?.camera || {}),
    preset: values.cameraPreset || 'full',
    zoom: Number(values.cameraZoom) || 1,
  }
  const subtitle = {
    ...(existing?.subtitle || {}),
    size: Number(values.subtitleSize) || 17,
  }
  const payload = {
    name: values.name,
    modelId: values.modelId,
    voiceId: values.voiceId,
    replySource: values.replySource,
    llmProviderId: values.llmProviderId,
    asrProviderId: values.asrProviderId,
    persona: values.persona,
    greeting: values.greeting,
    suggestions,
    camera,
    subtitle,
    knowledgeEnabled: Boolean(body.querySelector('input[name="knowledgeEnabled"]')?.checked),
    rulesEnabled: Boolean(body.querySelector('input[name="rulesEnabled"]')?.checked),
    voice: {
      ...(existing?.voice || {}),
      enabled: Boolean(body.querySelector('input[name="voiceEnabled"]')?.checked),
      bargeIn: Boolean(body.querySelector('input[name="voiceBargeIn"]')?.checked),
      language: String(values.voiceLanguage || '').trim() || null,
      hotwords: String(values.voiceHotwords || '')
        .split(/[,，]/)
        .map((item) => item.trim())
        .filter(Boolean),
      wake: {
        ...(existing?.voice?.wake || {}),
        enabled: Boolean(body.querySelector('input[name="wakeEnabled"]')?.checked),
        keywords: String(values.wakeKeywords || '')
          .split(/[,，]/)
          .map((item) => item.trim())
          .filter(Boolean),
        threshold: Number(values.wakeThreshold) || 0.25,
        conversationSeconds: Number(values.wakeConversationSeconds) || 20,
      },
      vad: {
        ...(existing?.voice?.vad || {}),
        minSilenceMs: Number(values.vadMinSilenceMs) || 600,
        minSpeechMs: Number(values.vadMinSpeechMs) || 200,
        maxSpeechMs: Number(values.vadMaxSpeechMs) || 15000,
      },
      filler: {
        ...(existing?.voice?.filler || {}),
        enabled: Boolean(body.querySelector('input[name="fillerEnabled"]')?.checked),
        delayMs: Number(values.fillerDelayMs) || 800,
        phrases: String(values.fillerPhrases || '')
          .split(/[,，]/).map((s) => s.trim()).filter(Boolean),
        thinkingAction: values.fillerThinkingAction || '',
        cooldownMs: Number(values.fillerCooldownMs) || 8000,
      },
      emotion: {
        ...(existing?.voice?.emotion || {}),
        enabled: Boolean(body.querySelector('input[name="emotionEnabled"]')?.checked),
        mapping: Object.fromEntries(
          Object.keys(EMOTION_LABELS).map((key) => [key, values[`emotionMap_${key}`] || ''])
        ),
      },
      speaker: {
        ...(existing?.voice?.speaker || {}),
        enabled: Boolean(body.querySelector('input[name="speakerEnabled"]')?.checked),
        ownerOnly: Boolean(body.querySelector('input[name="speakerOwnerOnly"]')?.checked),
        threshold: Number(values.speakerThreshold) || 0.6,
      },
      translate: {
        ...(existing?.voice?.translate || {}),
        enabled: Boolean(body.querySelector('input[name="translateEnabled"]')?.checked),
        autoDetect: Boolean(body.querySelector('input[name="translateAutoDetect"]')?.checked),
        targetLanguage: String(values.translateTargetLanguage || '').trim() || 'zh',
        providerId: values.translateProviderId || null,
      },
    },
  }
  return payload
}

async function removeStage(stage) {
  if (!confirm(`删除舞台「${stage.name || stage.id}」？`)) return
  await api(`/admin/api/stages/${stage.id}`, { method: 'DELETE' })
  await refresh()
  toast('已删除')
}

export { editStage, newStage, removeStage, renderStages, stageForm, stagePayload }
