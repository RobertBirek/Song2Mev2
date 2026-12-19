import { defaultRhythm, detectBeat, detectTempoMap } from "./src/beat";
import { detectStrokes } from "./src/musicTiming";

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

// Five bars at 100 BPM, then one bar of eight equal guitar attacks at 120 BPM.
const levels = new Float32Array(1400);
for (let frame = 1200; frame < 1400; frame += 25) levels.fill(.8, frame, frame + 5);
const strokes = detectStrokes(levels, { ...defaultRhythm, bpm: 100, changes: [{ at: 12, bpm: 120 }] });
if (strokes.size !== 8 || Array.from("↓↑↓↑↓↑↓↑").some((direction, i) =>
  strokes.get(40 + i)?.direction !== direction || !strokes.get(40 + i)?.accent)) {
  throw new Error(`Strumming after tempo change: ${JSON.stringify([...strokes])}`);
}
console.log("Eighth notes after 100 → 120 BPM at 12 s:", strokes.size);

// One onset can span the midpoint between two close slots at a tempo marker.
const boundary = { ...defaultRhythm, changes: [{ at: .34, bpm: 100 }] };
const pulse = new Float32Array(60);
pulse.fill(.8, 29, 34);
const single = detectStrokes(pulse, boundary);
if (single.size !== 1 || single.get(1)?.direction !== "↑") {
  throw new Error(`Single attack near tempo marker: ${JSON.stringify([...single])}`);
}
pulse.fill(0);
pulse.fill(.8, 25, 28);
pulse.fill(.8, 34, 37);
const pair = detectStrokes(pulse, boundary);
if (pair.size !== 2 || !pair.has(1) || !pair.has(8)) throw new Error("Separate attacks near tempo marker merged");
console.log("Attacks near 120 → 100 BPM at 0.34 s:", single.size, pair.size);

async function verifyChanges() {
  const cases: [number[], number][] = [
    [[100, 120], 12], [[120, 90, 120], 16], [[120, 120], 12], [[100, 120, 100], 12],
    [[140, 100], 12], [[80, 130], 12], [[90, 130, 110], 16],
  ];
  for (const [tempos, span] of cases) {
    const duration = tempos.length * span;
    const samples = new Float32Array(rate * duration);
    const expected = [];
    for (const [index, bpm] of tempos.entries()) {
      if (index && bpm !== tempos[index - 1]) expected.push({ at: index * span, bpm });
      for (let beat = 0; beat * 60 / bpm < span - .01; beat++) {
        const first = Math.round((index * span + beat * 60 / bpm) * rate);
        samples.fill(.8, first, first + 360);
      }
    }
    const result = await detectTempoMap({ sampleRate: rate, duration, numberOfChannels: 1,
      getChannelData: () => samples } as AudioBuffer, new AbortController().signal);
    if ((result && result.bpm !== tempos[0]) || JSON.stringify(result?.changes ?? []) !== JSON.stringify(expected)) {
      throw new Error(`Tempo map regression for ${tempos.join(", ")}`);
    }
  }
  console.log("Tempo maps verified", cases.length);
}
void verifyChanges();
