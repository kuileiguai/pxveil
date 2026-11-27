// Main-thread client for the wake detector Worker.
// Bundled for the same reason as the worker: the package's index.js imports
// "@moeru/eventa/adapters/webworkers", which a browser cannot resolve bare.
export { createKeywordSpotter } from '@sherpaw/kws'