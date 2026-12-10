import { analyzeHarmony } from "./harmony";

self.onmessage = ({ data }: MessageEvent<{ samples: Float32Array; sampleRate: number }>) => {
  self.postMessage(analyzeHarmony(data.samples, data.sampleRate));
};
