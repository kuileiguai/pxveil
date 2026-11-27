import { defineConfig } from 'vite'
import { resolve } from 'node:path'

export default defineConfig({
  // Chunks are fetched from /assets/cubism/. With the default base "/" Vite
  // writes preload URLs as "/chunk-*.js", which 404 at the site root.
  base: './',
  build: {
    outDir: '../assets/cubism',
    emptyOutDir: true,
    rollupOptions: {
      // The stage page imports these files dynamically and reads their named
      // export. A plain app build drops entry exports, leaving CubismStage
      // undefined, so keep them.
      preserveEntrySignatures: 'strict',
      input: {
        cubism: resolve(import.meta.dirname, 'src/index.js'),
        cubism2: resolve(import.meta.dirname, 'src/legacy.js'),
      },
      output: {
        format: 'es',
        entryFileNames: '[name].js',
        chunkFileNames: 'chunk-[name]-[hash].js',
        manualChunks: undefined,
      },
    },
    minify: 'esbuild',
    target: 'es2022',
  },
})
