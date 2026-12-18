import { detectChord } from "./src/liveChord";
import { editableChords, chordParts, intervals, guitarShape } from "./src/harmony";

const binHz = 44100 / 8192;
const tuning = [40, 45, 50, 55, 59, 64];

// Model isolated spectral peaks, with the nth harmonic at 1/n amplitude.
// This tests the classifier independently of microphone and room acoustics.
function spectrum(notes: number[], cents: number, harmonics: number) {
  const data = new Float32Array(4096).fill(-110);
  for (const note of notes) {
    for (let h = 1; h <= harmonics; h++) {
      const center = 440 * 2 ** ((note - 69 + cents / 100) / 12) * h / binHz;
      const top = -20 - 20 * Math.log10(h);
      for (let i = Math.floor(center) - 2; i < Math.floor(center) + 4; i++) {
        data[i] = Math.max(data[i], top - 5 * (i - center) ** 2);
      }
    }
  }
  return data;
}

let failed = false;
for (const [mode, cents, harmonics] of [
  ["root", 0, 1], ["guitar", 0, 1], ["guitar", 0, 4], ["guitar", 15, 4],
  ["guitar", -44, 4], ["guitar", 44, 4],
] as const) {
  const errors = [];
  for (const chord of editableChords) {
    const { pitch, quality } = chordParts(chord);
    const notes = mode === "root" ? intervals[quality].map(n => n + pitch + 48)
      : guitarShape(chord).flatMap((f, i) => f === null ? [] : tuning[i] + f);
    const detected = detectChord(spectrum(notes, cents, harmonics), binHz);
    if (detected !== chord) errors.push({ chord, detected });
  }
  console.log({ mode, cents, harmonics, correct: editableChords.length - errors.length, errors });
  if (errors.length) failed = true;
}
if (failed) throw new Error("Unrecognized synthetic chords");
