/* Rail group folding, persisted per browser. */

import { NAV_GROUPS, NAV_GROUP_KEY } from './labels.js'
import { navCollapsed, setNavCollapsed } from './state.js'
function navGroupState() {
  if (navCollapsed) return navCollapsed
  try {
    const saved = JSON.parse(localStorage.getItem(NAV_GROUP_KEY) || 'null')
    setNavCollapsed(new Set(Array.isArray(saved) ? saved : []))
  } catch {
    setNavCollapsed(new Set())
  }
  return navCollapsed
}

function persistNavGroups() {
  try {
    localStorage.setItem(NAV_GROUP_KEY, JSON.stringify([...navGroupState()]))
  } catch { /* private mode still gets in-memory folding */ }
}

function applyNavGroups() {
  for (const group of document.querySelectorAll('.nav-group')) {
    const collapsed = navGroupState().has(group.dataset.group)
    group.classList.toggle('collapsed', collapsed)
    group.querySelector('.nav-group-head')?.setAttribute('aria-expanded', String(!collapsed))
  }
}

function setNavGroup(groupId, collapsed) {
  const state = navGroupState()
  if (collapsed) state.add(groupId)
  else state.delete(groupId)
  persistNavGroups()
  applyNavGroups()
}

function initNavGroups() {
  const groups = [...document.querySelectorAll('.nav-group')]
  let stored = null
  try {
    stored = localStorage.getItem(NAV_GROUP_KEY)
  } catch { /* storage unavailable */ }
  // First visit opens on the pinned stage entry alone; all groups start
  // folded. After that the operator's own folding is restored.
  if (stored === null) {
    const state = navGroupState()
    for (const group of groups) state.add(group.dataset.group)
    persistNavGroups()
  }
  for (const group of groups) {
    const count = group.querySelector('.nav-group-count')
    if (count) count.textContent = String(group.querySelectorAll('.nav-item').length)
    group.querySelector('.nav-group-head')?.addEventListener('click', () => {
      setNavGroup(group.dataset.group, !group.classList.contains('collapsed'))
    })
  }
  applyNavGroups()
}

function revealNavGroup(view) {
  const groupId = NAV_GROUPS[view]
  if (!groupId) return
  const group = document.querySelector(`.nav-group[data-group="${groupId}"]`)
  if (group?.classList.contains('collapsed')) setNavGroup(groupId, false)
}

export { applyNavGroups, initNavGroups, navGroupState, persistNavGroups, revealNavGroup, setNavGroup }
