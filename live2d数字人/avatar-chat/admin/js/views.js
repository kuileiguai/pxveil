/* Rail navigation: which view is showing, and what it renders.

   `setView` is the single entry point — the nav buttons, the labs' reload
   buttons and boot all go through it, so the "tear down the previous view"
   rule lives in exactly one place.

   This module imports every view module and they import it back for `setView`.
   That cycle is fine for function declarations: both sides are hoisted and only
   call each other after boot, never during module evaluation.
*/

import { $, api, el, icon } from './core.js'
import { TITLES } from './labels.js'
import { revealNavGroup } from './nav.js'
import { currentView, data, setCurrentView, setData } from './state.js'

import { newStage, renderStages } from './stages.js'
import { renderModels, uploadModel } from './models.js'
import { newProvider } from './providers.js'
import { renderAsr } from './asr.js'
import { renderTts } from './tts.js'
import { renderLlm } from './llm.js'
import { newVoice } from './voices.js'
import { newKnowledge, renderKnowledge, uploadKnowledge } from './knowledge.js'
import { newRule, renderRules } from './rules.js'
import { newGlossary, renderGlossary } from './glossary.js'
import { enrollSpeaker, renderSpeakers } from './speakers.js'
import { disposeLab, renderMotionLab } from './motionlab.js'
import { disposeParams, renderParams } from './paramlab.js'
import { renderConsole } from './console.js'
import { renderLife } from './life.js'
import { renderDataset } from './dataset.js'

function setView(view) {
  // The motion lab owns a WebGL context and a pointer listener; drop them as
  // soon as another view is opened, otherwise a stale model keeps listening.
  if (currentView === 'motionlab' && view !== 'motionlab') disposeLab()
  if (currentView === 'params' && view !== 'params') disposeParams()
  setCurrentView(view)
  for (const button of document.querySelectorAll('.nav-item')) {
    const active = button.dataset.view === view
    button.classList.toggle('active', active)
    // aria-current tells a screen reader which entry is the page being shown;
    // the visual pill alone carries that only for sighted users.
    if (active) button.setAttribute('aria-current', 'page')
    else button.removeAttribute('aria-current')
  }
  revealNavGroup(view)
  for (const group of document.querySelectorAll('.nav-group')) {
    group.classList.toggle('has-active', Boolean(group.querySelector('.nav-item.active')))
  }
  for (const section of document.querySelectorAll('.view')) {
    section.classList.toggle('hidden', section.id !== `view-${view}`)
  }
  const [title, sub] = TITLES[view]
  $('view-title').textContent = title
  $('view-sub').textContent = sub
  $('view-chip').replaceChildren(icon(view))
  renderTopbar()
  render()
}

function renderTopbar() {
  const host = $('topbar-actions')
  host.replaceChildren()
  if (currentView === 'stages') {
    host.append(el('button', { class: 'btn primary', text: '+ 新舞台', onclick: newStage }))
  } else if (currentView === 'models') {
    host.append(el('button', { class: 'btn primary', text: '↑ 上传模型', onclick: uploadModel }))
  } else if (currentView === 'asr') {
    host.append(el('button', { class: 'btn primary', text: '+ 新供应商', onclick: () => newProvider('asr') }))
  } else if (currentView === 'tts') {
    host.append(
      el('button', { class: 'btn', text: '+ 新音色', onclick: newVoice }),
      el('button', { class: 'btn primary', text: '+ 新供应商', onclick: () => newProvider('tts') }),
    )
  } else if (currentView === 'llm') {
    host.append(el('button', { class: 'btn primary', text: '+ 新供应商', onclick: () => newProvider('llm') }))
  } else if (currentView === 'knowledge') {
    host.append(
      el('button', { class: 'btn', text: '↑ 上传文件', onclick: uploadKnowledge }),
      el('button', { class: 'btn primary', text: '+ 粘贴文本', onclick: newKnowledge }),
    )
  } else if (currentView === 'rules') {
    host.append(el('button', { class: 'btn primary', text: '+ 新规则', onclick: newRule }))
  } else if (currentView === 'glossary') {
    host.append(el('button', { class: 'btn primary', text: '+ 新术语', onclick: newGlossary }))
  } else if (currentView === 'speakers') {
    host.append(el('button', { class: 'btn primary', text: '+ 注册声纹', onclick: enrollSpeaker }))
  } else if (currentView === 'motionlab') {
    host.append(el('button', { class: 'btn', text: '↻ 重新加载模型', onclick: () => renderMotionLab() }))
  } else if (currentView === 'params') {
    host.append(el('button', { class: 'btn', text: '↻ 重新加载模型', onclick: () => renderParams() }))
  }
}

function render() {
  if (!data) return
  if (currentView === 'stages') renderStages()
  else if (currentView === 'models') renderModels()
  else if (currentView === 'life') renderLife()
  else if (currentView === 'asr') renderAsr()
  else if (currentView === 'tts') renderTts()
  else if (currentView === 'llm') renderLlm()
  else if (currentView === 'knowledge') renderKnowledge()
  else if (currentView === 'rules') renderRules()
  else if (currentView === 'glossary') renderGlossary()
  else if (currentView === 'speakers') renderSpeakers()
  else if (currentView === 'motionlab') renderMotionLab()
  else if (currentView === 'params') renderParams()
  else if (currentView === 'dataset') renderDataset()
  else if (currentView === 'console') renderConsole()
}

/* ---------- stages ---------- */

async function refresh() {
  const overview = await api('/admin/api/overview')
  setData(overview)
  $('open-pages').textContent = `${overview.openPages} 个页面在线`
  $('config-path').textContent = overview.stats.path
  render()
}

export { refresh, render, renderTopbar, setView }
