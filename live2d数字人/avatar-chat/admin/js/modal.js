/* The one modal used by every form, and the form field builders. */

import { $, el, toast } from './core.js'
let modalSubmit = null
let modalReturnFocus = null

function openModal(title, body, onSubmit) {
  // Remember where focus came from: a dialog that dumps the user back at the
  // top of the document is a keyboard trap's quieter cousin.
  if (!$('modal').classList.contains('hidden')) return
  modalReturnFocus = document.activeElement
  $('modal-title').textContent = title
  const host = $('modal-body')
  host.replaceChildren(...[].concat(body))
  modalSubmit = onSubmit
  $('modal').classList.remove('hidden')
  // File inputs are replaced by a visible picker button (see core.js), so they
  // must not steal the initial focus.
  const first = host.querySelector('input:not(.visually-hidden), select, textarea')
  if (first) setTimeout(() => first.focus(), 30)
}

function closeModal() {
  $('modal').classList.add('hidden')
  modalSubmit = null
  if (modalReturnFocus && typeof modalReturnFocus.focus === 'function') {
    modalReturnFocus.focus()
  }
  modalReturnFocus = null
}

$('modal-cancel').onclick = closeModal
$('modal-ok').onclick = async () => {
  if (!modalSubmit) return closeModal()
  try {
    await modalSubmit()
    closeModal()
  } catch (error) {
    toast(error.message)
  }
}

$('modal').addEventListener('click', (event) => {
  if (event.target === $('modal')) closeModal()
})

// Escape closes the dialog; the drawer handles its own Escape first because it
// listens on document and stops propagation when it is open.
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return
  if ($('modal').classList.contains('hidden')) return
  event.preventDefault()
  closeModal()
})

function field(label, control, hint) {
  return el('div', { class: 'field' }, [
    el('label', { text: label }),
    control,
    hint ? el('span', { class: 'hint', text: hint }) : null,
  ])
}

function input(name, value = '', attrs = {}) {
  return el('input', { name, value: value ?? '', ...attrs })
}

function select(name, options, value) {
  const node = el('select', { name })
  for (const [optionValue, label] of options) {
    const option = el('option', { value: optionValue, text: label })
    if (String(optionValue) === String(value)) option.selected = true
    node.append(option)
  }
  return node
}

function textarea(name, value = '', attrs = {}) {
  const node = el('textarea', { name, ...attrs })
  node.value = value
  return node
}

function formValues(host) {
  const out = {}
  for (const node of host.querySelectorAll('input, select, textarea')) {
    if (!node.name) continue
    out[node.name] = node.type === 'checkbox' ? node.checked : node.value
  }
  return out
}

export { closeModal, field, formValues, input, modalSubmit, openModal, select, textarea }
