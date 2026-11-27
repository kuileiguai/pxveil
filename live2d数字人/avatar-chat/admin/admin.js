/* Console entry point: boot the rail, then the first view.

   Everything else lives under ./js. The only ordering constraint is that
   `initNavGroups` runs before the first `setView`, because it creates the
   folding state `revealNavGroup` reads.
*/

import { decorate, toast } from './js/core.js'
import { initBackground } from './js/background.js'
import { initNavGroups } from './js/nav.js'
import { refresh, setView } from './js/views.js'

initBackground()
initNavGroups()
for (const button of document.querySelectorAll('.nav-item')) {
  button.onclick = () => setView(button.dataset.view)
}

/* Icons are injected after every DOM swap (views, modals, search hits, lab
   lists). One rAF-debounced pass; decorate() is idempotent so the mutations it
   makes itself settle after a single extra no-op pass. */
let decorateQueued = false
new MutationObserver(() => {
  if (decorateQueued) return
  decorateQueued = true
  requestAnimationFrame(() => {
    decorateQueued = false
    decorate()
  })
}).observe(document.body, { childList: true, subtree: true })
decorate()

refresh()
  .then(() => setView('stages'))
  .catch((error) => toast(error.message))
