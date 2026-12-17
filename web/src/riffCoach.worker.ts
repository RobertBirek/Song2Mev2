import { pitchDetector } from "./vocalCoach";

export type Attack = { time: number; pitch: number };

self.onmessage = ({ data }: MessageEvent<{ samples: Float32Array; rate: number }>) => {
  const { samples, rate } = data;
  const stride = Math.max(1, Math.floor(rate / 8000));
  const signal = new Float32Array(Math.floor(samples.length / stride));
  for (let i = 0; i < signal.length; i++) {
    let sum = 0;
    for (let k = 0; k < stride; k++) sum += samples[i * stride + k];
    signal[i] = sum / stride;
  }
  // Allow the low E of a bass even when transposed down six semitones.
  const detect = pitchDetector(rate / stride, 28, 1900);
  const attacks: Attack[] = [];
  let candidate = 0, frames = 0, last = 0;
  for (let i = 0; i < signal.length * stride / rate * 100; i++) {
    const pitch = Math.round(detect(signal, i / 100));
    if (pitch !== candidate) {
      candidate = pitch;
      frames = 0;
    }
    // Require three consecutive frames for a new pitch or a gap between repeated notes.
    if (++frames !== 3 || candidate === last) continue;
    last = candidate;
    if (last) attacks.push({ time: (i - 2) / 100, pitch: last });
  }
  self.postMessage(attacks);
};
