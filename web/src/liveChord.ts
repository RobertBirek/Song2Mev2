import { chordParts, editableChords, intervals } from "./harmony";

const templates = editableChords.map(name => {
  const { pitch, quality } = chordParts(name);
  return { name, notes: intervals[quality].map(n => (pitch + n) % 12) };
});

// AnalyserNode reports decibels. Interpolate local maxima before rounding
// to semitones, especially for the closely spaced low guitar notes.
export function detectChord(spectrum: Float32Array, binHz: number): string {
  const chroma = new Float32Array(12);
  const fundamentals: { pitch: number; hz: number; strength: number }[] = [];
  let bass = -1;
  const frequencies = new Float32Array(12);
  const end = Math.min(spectrum.length - 1, Math.ceil(1000 / binHz));
  let peak = -Infinity;
  for (let i = Math.floor(75 / binHz); i < end; i++) peak = Math.max(peak, spectrum[i]);
  if (peak < -60) return "";
  const peaks = [];
  let real = 0, imaginary = 0, weight = 0;
  for (let i = Math.floor(75 / binHz); i < end; i++) {
    const left = spectrum[i - 1], mid = spectrum[i], right = spectrum[i + 1];
    if (mid < peak - 22 || mid <= left || mid <= right) continue;
    const hz = (i + .5 * (left - right) / (left + right - 2 * mid)) * binHz;
    const note = 69 + 12 * Math.log2(hz / 440);
    if (!Number.isFinite(note)) continue;
    const strength = 10 ** ((mid - peak) / 20) / Math.sqrt(Math.max(1, hz / 400));
    peaks.push({ note, hz, strength, mid });
    // Circular mean of fractional semitones, weighted towards fundamentals.
    real += strength ** 2 * Math.cos(2 * Math.PI * note);
    imaginary += strength ** 2 * Math.sin(2 * Math.PI * note);
    weight += strength ** 2;
  }
  const offset = Math.atan2(imaginary, real) / (2 * Math.PI);
  const tuning = peaks.length >= 3 && Math.hypot(real, imaginary) > .85 * weight &&
    Math.abs(offset) < .48 ? offset : 0;
  for (const { note, hz, strength, mid } of peaks) {
    const tuned = note - tuning;
    if (Math.abs(tuned - Math.round(tuned)) > .42) continue;
    const pitch = Math.round(tuned) % 12;
    if (bass < 0 && mid >= peak - 16) bass = pitch;
    if (hz <= 340) fundamentals.push({ pitch, hz, strength });
    if (strength > chroma[pitch]) {
      chroma[pitch] = strength;
      frequencies[pitch] = hz;
    }
  }
  const total = chroma.reduce((a, b) => a + b, 0);
  let best = .72, result = "";
  for (const { name, notes } of templates) {
    if (notes.some(n => chroma[n] < .11)) continue;
    // A weak third harmonic of the third can mimic a seventh (E3 → B4
    // in C major). Keep independent notes and strongly played sevenths.
    if (notes.length === 4 && fundamentals.some(({ pitch, hz, strength }) =>
      notes.includes(pitch) && Math.abs(frequencies[notes[3]] / hz - 3) < .03 &&
      chroma[notes[3]] < .45 * strength)) continue;
    // Test only the chord's own pitches: background notes and remnants of
    // the previous chord cannot turn one string's partials into a triad.
    const lowest = Math.min(...notes.map(n => frequencies[n]));
    if (notes.every(n => {
      const ratio = frequencies[n] / lowest;
      return Math.abs(ratio - Math.round(ratio)) <= .025 * ratio;
    })) continue;
    const share = notes.reduce((sum, n) => sum + chroma[n], 0) / total;
    const score = share + (bass === notes[0] ? .06 : 0) - (notes.length - 3) * .08;
    if (score > best) { best = score; result = name; }
  }
  return result;
}

export function timingLabel(ms: number) {
  return `${Math.abs(ms) <= 150 ? "W rytmie" : ms < 0 ? "Za wcześnie" : "Za późno"} · ${ms > 0 ? "+" : ""}${ms} ms`;
}
