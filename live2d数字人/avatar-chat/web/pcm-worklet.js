// AudioWorklet: forward microphone frames to the main thread.
//
// The context is created at 16 kHz, so the browser resamples for us and this
// processor stays trivial — no resampling maths, no drift. Frames are 128
// samples; the main thread batches them before sending so the socket sees
// ~64 ms messages instead of ~8 ms ones.
class PcmProcessor extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0]?.[0]
    if (channel?.length) this.port.postMessage(channel.slice(0))
    // Keep the node alive even while the mic is silent: the server's VAD needs
    // the silence to decide the user stopped talking.
    return true
  }
}

registerProcessor('pcm-capture', PcmProcessor)