import FFT from "fft.js";

export const pitchNames = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
export const chordNames = pitchNames.flatMap((name) => [name, `${name}m`]);
export const editableChords = pitchNames.flatMap((pitch) => ["", "m", "7", "maj7", "m7"].map((quality) => pitch + quality));
export const intervals: Record<string, number[]> = {
  "": [0, 4, 7], m: [0, 3, 7], "7": [0, 4, 7, 10], maj7: [0, 4, 7, 11], m7: [0, 3, 7, 10],
};

export function chordParts(chord: string) {
  const root = /^[A-G][#b]?/.exec(chord)?.[0] ?? "";
  return { pitch: pitchNames.indexOf(root), quality: chord.slice(root.length) };
}

export function transpose(chord: string, semitones: number) {
  const { pitch, quality } = chordParts(chord);
  return pitch < 0 ? "" : pitchNames[((pitch + semitones) % 12 + 12) % 12] + quality;
}

const openShapes: Record<string, (number | null)[]> = {
  C: [null, 3, 2, 0, 1, 0], D: [null, null, 0, 2, 3, 2], Dm: [null, null, 0, 2, 3, 1],
  E: [0, 2, 2, 1, 0, 0], Em: [0, 2, 2, 0, 0, 0], G: [3, 2, 0, 0, 0, 3],
  A: [null, 0, 2, 2, 2, 0], Am: [null, 0, 2, 2, 1, 0],
};

export function guitarShape(chord: string) {
  if (openShapes[chord]) return openShapes[chord];
  const { pitch, quality } = chordParts(chord);
  const minor = quality.startsWith("m") && quality !== "maj7";
  const seventh = quality.endsWith("7");
  const fretE = (pitch + 8) % 12, fretA = (pitch + 3) % 12;
  return fretE <= fretA
    ? [fretE, fretE + 2, fretE + (seventh ? Number(quality === "maj7") : 2), fretE + (minor ? 0 : 1), fretE, fretE]
    : [null, fretA, fretA + 2, fretA + (seventh ? Number(quality === "maj7") : 2), fretA + (minor ? 1 : 2), fretA];
}

export type Harmony = {
  key: string;
  uncertain: boolean;
  changes: { time: number; chord: string }[];
};

const majorProfile = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88];
const minorProfile = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17];
const size = 4096;
const step = 0.5;

export function bestKey(total: Float64Array) {
  const mean = total.reduce((sum, value) => sum + value, 0) / 12;
  const spread = Math.hypot(...total.map((value) => value - mean));
  const scores = chordNames.map((key, index) => {
    const root = Math.floor(index / 2);
    const profile = index % 2 ? minorProfile : majorProfile;
    const center = profile.reduce((sum, value) => sum + value, 0) / 12;
    const centered = profile.map((value) => value - center);
    const correlation = centered.reduce((sum, value, pitch) => sum + value * (total[(root + pitch) % 12] - mean), 0);
    return { key, score: spread ? correlation / (spread * Math.hypot(...centered)) : 0 };
  }).sort((a, b) => b.score - a.score);
  return { key: scores[0].score >= 0.35 ? scores[0].key : "",
    uncertain: scores[0].score < 0.65 || scores[0].score - scores[1].score < 0.09 };
}

export function spectrum(samples: Float32Array, sampleRate: number) {
  const fft = new FFT(size);
  const input = new Float64Array(size);
  const output = fft.createComplexArray();
  const taper = input.map((_, i) => 0.5 - 0.5 * Math.cos(2 * Math.PI * i / (size - 1)));
  const magnitude = new Float64Array(Math.ceil(1700 * size / sampleRate));
  return (center: number) => {
    const start = Math.round(center * sampleRate) - size / 2;
    for (let i = 0; i < size; i++) input[i] = (samples[start + i] ?? 0) * taper[i];
    fft.realTransform(output, input);
    let peak = 0;
    for (let bin = 0; bin < magnitude.length; bin++) {
      magnitude[bin] = Math.hypot(output[bin * 2], output[bin * 2 + 1]);
      if (bin >= Math.ceil(45 * size / sampleRate)) peak = Math.max(peak, magnitude[bin]);
    }
    const chroma = new Float64Array(12);
    const bass = new Float64Array(12);
    let fundamental = 0, polyphonic = false;
    for (let bin = Math.ceil(45 * size / sampleRate); bin < magnitude.length - 1; bin++) {
      const left = magnitude[bin - 1], middle = magnitude[bin], right = magnitude[bin + 1];
      if (middle < Math.max(0.35, peak * 0.09) || middle <= left || middle <= right) continue;
      const offset = (left - right) / (2 * (left - 2 * middle + right));
      const hz = (bin + offset) * sampleRate / size;
      const note = 69 + 12 * Math.log2(hz / 440);
      if (Math.abs(note - Math.round(note)) > 0.42) continue;
      const pitch = Math.round(note) % 12;
      const strength = middle / peak / Math.sqrt(Math.max(1, hz / 200));
      if (strength >= 0.19) {
        if (!fundamental) fundamental = hz;
        // One vibrating string can supply root, fifth and major third
        // through its first five harmonics alone.
        const multiple = Math.round(hz / fundamental);
        if (Math.abs(hz - multiple * fundamental) > Math.max(2, hz * 0.015)) polyphonic = true;
      }
      chroma[pitch] = Math.max(chroma[pitch], strength);
      if (hz < 200) bass[pitch] = Math.max(bass[pitch], strength);
    }
    const energy = chroma.reduce((sum, value) => sum + value, 0);
    return { chroma, bass, energy, polyphonic };
  };
}

export function analyzeHarmony(samples: Float32Array, sampleRate: number): Harmony {
  const frame = spectrum(samples, sampleRate);
  const total = new Float64Array(12);
  const detected: string[] = [];
  for (let time = 0; time * sampleRate < samples.length; time += step) {
    const { chroma, bass, energy } = frame(time + step / 2);
    let chord = "";
    let best = 0.55;
    if (energy) {
      chroma.forEach((value, pitch) => { total[pitch] += value / energy; });
      chordNames.forEach((label, index) => {
        const root = Math.floor(index / 2);
        const third = chroma[(root + (index % 2 ? 3 : 4)) % 12];
        const fifth = chroma[(root + 7) % 12];
        if (Math.min(chroma[root], third, fifth) < 0.12) return;
        const score = (chroma[root] + third + fifth) / energy + 0.08 * bass[root];
        if (score > best) { best = score; chord = label; }
      });
    }
    detected.push(chord);
  }
  const changes: Harmony["changes"] = [];
  detected.forEach((chord, index) => {
    const previous = detected[index - 1], next = detected[index + 1];
    const stable = previous === next && previous !== undefined ? previous : chord;
    if (stable !== (changes.at(-1)?.chord ?? "")) changes.push({ time: index * step, chord: stable });
  });
  return { ...bestKey(total), changes };
}
