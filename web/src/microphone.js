// The output is deliberately silent: never route a live microphone to speakers.
class Microphone extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = new Float32Array(2048);
    this.used = 0;
    this.port.onmessage = ({ data }) => {
      if (data === "stop") this.end = currentFrame;
      else this.end = data.end;
    };
  }

  process(inputs, outputs) {
    const input = inputs[0][0];
    const size = outputs[0][0].length;
    for (let i = 0; i < size; i++) {
      const frame = currentFrame + i;
      if (frame >= this.end) {
        if (this.used) this.send();
        this.port.postMessage({ done: true, frame });
        return false;
      }
      if (!this.used) this.first = frame;
      this.block[this.used++] = input?.[i] ?? 0;
      if (this.used === this.block.length) this.send();
    }
    return true;
  }

  send() {
    const samples = this.block.slice(0, this.used);
    this.port.postMessage({ frame: this.first, samples }, [samples.buffer]);
    this.used = 0;
  }
}
registerProcessor("song2me-microphone", Microphone);
