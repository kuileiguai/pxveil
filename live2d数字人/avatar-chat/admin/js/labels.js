/* Every human-facing word list and the rail's group map. */
const EXPRESSION_LABELS = {
  smile: '笑', shy: '害羞', angry: '生气', sad: '难过', surprised: '惊讶', neutral: '自然',
}

const ACTION_LABELS = { nod: '点头', shake: '摇头', tilt: '歪头', hop: '跳一下', shy: '害羞' }
// A6 情感 TTS 的情感词 / A7 情绪感知的用户情绪类别，共用一套词表。

const EMOTION_LABELS = { happy: '开心', sad: '难过', angry: '生气', anxious: '着急', calm: '平静', neutral: '自然' }

const REPLY_LABELS = { rules: '本地规则', llm: '大模型', script: '业务给定' }

const TITLES = {
  stages: ['舞台', '一个业务场景一个舞台：绑模型、音色、回复源。'],
  models: ['模型库', '上传 Cubism（含 2.1）或 LivLiv 模型包，配置语义映射与构图。'],
  life: ['生命感', '待机节拍、主动说话、存在感知、情绪与视线。全部可关，默认克制。'],
  asr: ['语音识别', '配置识别供应商，上传音频当场验证。换一家只改这张卡片，舞台不动。'],
  tts: ['语音合成', '供应商、音色与合成测试台在一页。可调参数由每家厂商自己声明。'],
  llm: ['大模型', '配置大模型供应商，直连厂商做流式对话测试。'],
  knowledge: ['知识库', '上传资料，回答时自动检索相关段落，让数字人答业务问题。'],
  rules: ['互动规则', '关键词命中就直接回复，优先于大模型。'],
  glossary: ['术语表', '品牌名 / 专名一份数据两处用：自动补 ASR 热词，约束外译永远译对。'],
  speakers: ['声纹', '本地注册说话人声纹，区分主人与访客。声纹是生物特征，不出机。'],
  motionlab: ['动作调试', '逐个试播动作和表情，核对业务词与模型 id 是否对应，并开关眼神跟随。'],
  params: ['参数调试', '像 Cubism Viewer 一样逐项拖动参数、调整部件透明度，并保存成可复用的参数快照。'],
  dataset: ['训练数据', '多音色合成唤醒词语料，自动增强与质检，导出可直接训练的压缩包。'],
  console: ['调试台', '用业务流程同一条路径发一条 utterance，看事件和状态。'],
}

const KIND_LABELS = { asr: '语音识别', tts: '语音合成', llm: '大模型' }

// Rail groups: a view maps to one collapsible section, or to null for the
// pinned stage entry. The group heads are rendered from index.html so the
// rail still works (and degrades to a flat row on mobile) without JS.

const NAV_GROUPS = {
  models: 'character',
  life: 'character',
  motionlab: 'character',
  params: 'character',
  knowledge: 'dialog',
  rules: 'dialog',
  glossary: 'dialog',
  asr: 'service',
  tts: 'service',
  llm: 'service',
  speakers: 'service',
  dataset: 'train',
  console: 'tools',
}

const NAV_GROUP_KEY = 'avatar-admin.nav-groups'

export { ACTION_LABELS, EMOTION_LABELS, EXPRESSION_LABELS, KIND_LABELS, NAV_GROUPS, NAV_GROUP_KEY, REPLY_LABELS, TITLES }
