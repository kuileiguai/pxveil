// Builds the client-side wake detector assets into assets/wake/.
//
// Two pieces, both consumed by web/wake-local.js:
//   kws-worker.js  the detector Worker (bundled: bare imports need resolving)
//   kws.wasm       the sherpa-onnx engine, copied by tools/pack_wake_wasm.py
//
// The model blob (preload.data) is packed from the local ONNX files by that
// same Python tool, so this build never touches the network.
import { build } from 'esbuild'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'

const out = resolve(import.meta.dirname, '../assets/wake')
mkdirSync(out, { recursive: true })

await build({
  entryPoints: [resolve(import.meta.dirname, 'src/wake-worker.js')],
  bundle: true,
  format: 'esm',
  outfile: resolve(out, 'kws-worker.js'),
  target: 'es2022',
  // The package reads import.meta.url to locate kws.wasm. Inside a Worker
  // there is no import.meta, so point it at the Worker's own URL.
  define: { 'import.meta.url': 'self.location.href' },
  alias: { 'node:module': resolve(import.meta.dirname, 'src/empty-shim.js') },
  minify: true,
})

// Main-thread side: creates the Worker and talks to it. Kept separate so the
// page never pulls the WASM glue into its own bundle.
await build({
  entryPoints: [resolve(import.meta.dirname, 'src/wake-client.js')],
  bundle: true,
  format: 'esm',
  outfile: resolve(out, 'kws-client.js'),
  target: 'es2022',
  minify: true,
})

console.log('wake worker built ->', out)