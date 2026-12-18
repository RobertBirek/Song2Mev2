import { StereoLimiter } from "./mixEffects";

declare const sampleRate: number;
declare class AudioWorkletProcessor { readonly port: MessagePort }
declare function registerProcessor(name: string, processor: typeof AudioWorkletProcessor): void;

class LimiterProcessor extends AudioWorkletProcessor {
  private limiter = new StereoLimiter(sampleRate);

  private active = true;

  constructor() {
    super();
    this.port.onmessage = ({ data }) => {
      if (data === "stop") {
        this.active = false;
        this.port.close();
      }
    };
  }

  process(inputs: Float32Array[][], outputs: Float32Array[][]) {
    const input = inputs[0];
    // Chromium can permanently stop the node on the first false return,
    // including the silent blocks before the scheduled start.
    if (!input.length || !this.active) return this.active;
    const [left, right] = outputs[0];
    left.set(input[0]);
    right.set(input[1] ?? input[0]);
    this.limiter.process(left, right, left.length);
    return true;
  }
}

registerProcessor("song2me-limiter", LimiterProcessor);
