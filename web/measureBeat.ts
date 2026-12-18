import { detectBeat } from "./src/beat";

const rate = 44100;
const duration = 15;
const bpms = [68, 79.5, 95, 107, 120, 139.8, 151, 174];
const anchor = .137;
let errors = 0;
for (const pattern of ["pulse", "offbeat", "accent", "sparse", "intro"]) {
  const results = [];
  for (const bpm of bpms) {
    const samples = new Float32Array(rate * duration);
    const step = 60 / bpm;
    function hit(time: number, gain: number) {
      const first = Math.round(time * rate);
      for (let i = 0; i < 1800 && first + i < samples.length; i++) {
        samples[first + i] += gain * Math.exp(-i / 450) * Math.sin(i * .15);
      }
    }
    for (let beat = 0; beat * step + anchor < duration; beat++) {
      if (pattern === "sparse" && beat % 5 === 3) continue;
      const at = anchor + beat * step;
      hit(at, pattern === "accent" && beat % 2 ? .35 : .8);
      if (pattern === "offbeat") hit(at + step / 2, .2);
      if (pattern === "intro" && !beat) hit(at - .12, 1);
    }
    const result = detectBeat({ sampleRate: rate, duration, numberOfChannels: 1,
      getChannelData: () => samples } as AudioBuffer);
    results.push({ bpm, detected: result?.bpm, errorMs: result ? Math.round((result.anchor - anchor) * 1000) : null });
  }
  const wrong = results.filter(r => r.detected !== r.bpm || r.errorMs === null || Math.abs(r.errorMs) > 1);
  errors += wrong.length;
  console.log({ pattern, correct: results.length - wrong.length, wrong });
}
if (errors) throw new Error("Tempo or anchor regression");
