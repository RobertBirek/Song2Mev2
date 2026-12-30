import { Mp3Encoder } from "@breezystack/lamejs";
import { cycle, mix, sampleRate } from "./practiceMix.js";
import type { Practice } from "./practiceScore";

type Job = Pick<Practice, "voices" | "bars"> & {
  samples: Record<string, Float32Array>;
  beats: number;
  end: number;
  parts: number[][];
};

self.onmessage = ({ data }: MessageEvent<Job>) => {
  const { voices, bars, beats, end, samples, parts } = data;
  const span = cycle(bars, beats, end, 0, bars.length - 1);
  const total = parts.flat().length * span.frames;
  let done = 0,
    progress = -1;
  const files = parts.map((passes) => {
    const encoder = new Mp3Encoder(1, sampleRate, 128);
    const blocks: BlobPart[] = [];
    for (const hand of passes) {
      for (let offset = 0; offset < span.frames; offset += 18432) {
        const pcm = new Float32Array(Math.min(span.frames - offset, 18432));
        mix(pcm, offset, hand, span, voices, samples);
        const block = encoder.encodeBuffer(Int16Array.from(pcm, (x) => Math.round(x * 32767)));
        blocks.push(new Uint8Array(block));
        done += pcm.length;
        const percent = Math.floor((100 * done) / total);
        if (percent !== progress) self.postMessage({ progress: (progress = percent) });
      }
    }
    blocks.push(new Uint8Array(encoder.flush()));
    return new Blob(blocks, { type: "audio/mpeg" });
  });
  self.postMessage({ files });
};
