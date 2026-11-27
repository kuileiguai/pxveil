// Worker entry for client-side wake detection.
//
// Bundled rather than served straight from node_modules: the package's ESM
// files import bare specifiers ("@sherpaw/preloader", "@moeru/eventa/...")
// which a browser cannot resolve without an import map.
import '@sherpaw/kws/worker'