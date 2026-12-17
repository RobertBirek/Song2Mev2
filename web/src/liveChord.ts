import { chordParts, editableChords, intervals } from "./harmony";

const templates = editableChords.map(name => {
  const { pitch, quality } = chordParts(name);
  return { name, notes: intervals[quality].map(n => (pitch + n) % 12) };
});

// AnalyserNode reports decibels. Interpolate local maxima before rounding
// to semitones, especially for the closely spaced low guitar notes.
export function detectChord(spectrum: Float32Array, binHz: number): string {
  const chroma = new Float32Array(12);
  let bass = -1;
  let fundamental = 0, independent = false;
  const end = Math.min(spectrum.length - 1, Math.ceil(1000 / binHz));
  let peak = -Infinity;
  for (let i = Math.floor(75 / binHz); i < end; i++) peak = Math.max(peak, spectrum[i]);
  if (peak < -60) return "";
  for (let i = Math.floor(75 / binHz); i < end; i++) {
    const left = spectrum[i - 1], mid = spectrum[i], right = spectrum[i + 1];
    if (mid < peak - 22 || mid <= left || mid <= right) continue;
    const hz = (i + .5 * (left - right) / (left + right - 2 * mid)) * binHz;
    const note = 69 + 12 * Math.log2(hz / 440);
    if (!Number.isFinite(note) || Math.abs(note - Math.round(note)) > .42) continue;
    // A single vibrating string can supply root, fifth and major third
    // through its first five partials. Require a second independent pitch.
    if (mid >= peak - 18) {
      if (!fundamental) fundamental = hz;
      const ratio = hz / fundamental;
      if (Math.abs(ratio - Math.round(ratio)) > .025 * ratio) independent = true;
    }
    const pitch = Math.round(note) % 12;
    if (bass < 0 && mid >= peak - 16) bass = pitch;
    chroma[pitch] = Math.max(chroma[pitch], 10 ** ((mid - peak) / 20) / Math.sqrt(Math.max(1, hz / 400)));
  }
  if (!independent) return "";
  const total = chroma.reduce((a, b) => a + b, 0);
  let best = .72, result = "";
  for (const { name, notes } of templates) {
    if (notes.some(n => chroma[n] < .11)) continue;
    const share = notes.reduce((sum, n) => sum + chroma[n], 0) / total;
    const score = share + (bass === notes[0] ? .06 : 0) - (notes.length - 3) * .08;
    if (score > best) { best = score; result = name; }
  }
  return result;
}

export function timingLabel(ms: number) {
  return `${Math.abs(ms) <= 150 ? "W rytmie" : ms < 0 ? "Za wcześnie" : "Za późno"} · ${ms > 0 ? "+" : ""}${ms} ms`;
}
