/* Console state shared by every view module.

   The values are exported as live bindings, so a module that only reads them
   (`if (currentView === 'params')`) needs no ceremony. Anything that assigns
   goes through a setter: an imported binding is read-only, and routing the
   writes through one place keeps "who changed this" greppable.
*/

export let data = null
export let currentView = 'stages'
export let eventSource = null
export let knowledgeCache = { documents: [], stats: { documents: 0, chunks: 0, chars: 0 } }
export let rulesCache = { rules: [] }
export let navCollapsed = null

export const setData = (value) => { data = value }
export const setCurrentView = (value) => { currentView = value }
export const setEventSource = (value) => { eventSource = value }
export const setKnowledgeCache = (value) => { knowledgeCache = value }
export const setRulesCache = (value) => { rulesCache = value }
export const setNavCollapsed = (value) => { navCollapsed = value }
