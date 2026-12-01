class PcmCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buffer = new Int16Array(1600);
    this.used = 0;
    this.stopped = false;
    this.port.onmessage = () => {
      this.stopped = true;
      this.publish();
      this.port.postMessage({ type: "finished" });
    };
  }

  publish() {
    if (this.used === 0) return;
    const samples = this.buffer.slice(0, this.used);
    this.port.postMessage({ type: "audio", samples }, [samples.buffer]);
    this.used = 0;
  }

  process(inputs) {
    if (this.stopped) return false;
    const channels = inputs[0];
    if (!channels?.length) return true;
    for (let i = 0; i < channels[0].length; i += 1) {
      let mono = 0;
      for (const channel of channels) mono += channel[i];
      mono = Math.max(-1, Math.min(1, mono / channels.length));
      this.buffer[this.used++] = Math.round(mono * (mono < 0 ? 32768 : 32767));
      if (this.used === this.buffer.length) this.publish();
    }
    return true;
  }
}

registerProcessor("pcm-capture", PcmCapture);
