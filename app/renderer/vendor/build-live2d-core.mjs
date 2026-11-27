/**
 * Rebuilds assets/core/live2d.min.js from the upstream Cubism 2.1 SDK.
 *
 * The npm package `live2d-widget` ships the SDK as an ES module whose top-level
 * names collide (it is a concatenation of several files), so it cannot be
 * bundled or loaded as a classic script as-is. The legacy Pixi runtime, however,
 * reads `window.Live2D` / `Live2DModelWebGL` as globals. This script drops the
 * `export { ... }` tail and assigns the same names onto `window`.
 *
 *   node renderer/vendor/build-live2d-core.mjs
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const src = join(here, 'live2d.core.mjs')
const dst = join(here, '..', '..', 'assets', 'core', 'live2d.min.js')

const text = readFileSync(src, 'utf8')
const body = text.slice(0, text.lastIndexOf('export{'))

const exported = [
  ['P', 'UtSystem'],
  ['q', 'UtDebug'],
  ['am', 'LDTransform'],
  ['au', 'LDGL'],
  ['Q', 'Live2D'],
  ['l', 'Live2DModelWebGL'],
  ['v', 'Live2DModelJS'],
  ['ao', 'Live2DMotion'],
  ['V', 'MotionQueueManager'],
  ['u', 'PhysicsHair'],
  ['ah', 'AMotion'],
  ['i', 'PartsDataID'],
  ['Z', 'DrawDataID'],
  ['n', 'BaseDataID'],
  ['z', 'ParamID'],
]

const glue = [
  ';(function (g) {',
  ...exported.map(([local, name]) => `  g.${name} = ${local};`),
  "})(typeof window !== 'undefined' ? window : globalThis);",
  '',
].join('\n')

writeFileSync(dst, body + glue, 'utf8')
console.log(`wrote ${dst}`)
