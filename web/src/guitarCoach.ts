import { chordParts, editableChords, intervals, spectrum, transpose, type Harmony } from "./harmony";
import type { Settings } from "./takes";
import type { Passage, Scores } from "./vocalCoach";

export type GuitarInput = Settings & {
  samples: Float32Array; rate: number; shift: number; changes: Harmony["changes"];
};
export type GuitarReport = Scores & {
  passages: Passage[]; transitions: number; chords: string[];
};
const hop = 0.05;
const templates = editableChords.map(label => {
  const { pitch, quality } = chordParts(label);
  return { label, pitch, notes: intervals[quality].map(i => (pitch + i) % 12) };
});

function identify({ chroma, bass, energy, polyphonic }: ReturnType<ReturnType<typeof spectrum>>) {
  if (!energy || !polyphonic) return "";
  let best = 0, second = 0, chord = "";
  for (const { label, pitch, notes } of templates) {
    // Require all chord members. A single prominent note or a power chord
    // cannot tell us whether the player chose major or minor.
    if (notes.some(note => chroma[note] < 0.19)) continue;
    const explained = notes.reduce((sum, note) => sum + chroma[note], 0) / energy;
    const score = explained + 0.055 * bass[pitch] - (notes.length === 4 ? 0.065 : 0);
    if (score > best) { second = best; best = score; chord = label; }
    else second = Math.max(second, score);
  }
  return best >= 0.72 && best - second >= 0.025 ? chord : "";
}

export function assessGuitar(input: GuitarInput): GuitarReport | "missing" | "unclear" {
  const { samples, rate, tempo, start, semitones, shift } = input;
  const duration = Math.min(samples.length / rate, (input.end - start) / tempo);
  const end = start + duration * tempo;
  const changes = input.changes.slice().sort((a, b) => a.time - b.time);
  const segments: { from: number; to: number; chord: string }[] = [];
  for (const [i, change] of changes.entries()) {
    const from = Math.max(start, change.time);
    const to = Math.min(end, changes[i + 1]?.time ?? end);
    if (to <= from) continue;
    const chord = transpose(change.chord, semitones);
    const last = segments.at(-1);
    if (last && last.chord === chord) last.to = to;
    else segments.push({ from, to, chord });
  }
  const chords = [...new Set(segments.map(s => s.chord).filter(Boolean))];
  if (!chords.length) return "missing";
  const frame = spectrum(samples, rate);
  const frames: string[] = [];
  for (let i = 0; (i + 0.5) * hop < duration; i++) {
    const time = (i + 0.5) * hop - shift / 1000;
    frames.push(time >= 0 && time < duration ? identify(frame(time)) : "");
  }
  // A window straddling a chord change can briefly resemble a seventh.
  const detected = frames.map((chord, i) => chord === frames[i - 1] || chord === frames[i + 1] ? chord : "");
  let known = 0, played = 0, correct = 0, transitions = 0, onTime = 0;
  const passages: Passage[] = [];
  const index = (time: number) => Math.round((time - start) / tempo / hop);
  for (const [i, { from, to, chord }] of segments.entries()) {
    if (!chord) continue;
    const a = index(from), b = Math.min(index(to), detected.length);
    let hits = 0, wrongStart = a, longest = 0, mistake = a;
    for (let j = a; j < b; j++) {
      known++;
      const actual = detected[j];
      if (actual !== detected[j - 1]) wrongStart = j;
      if (!actual) continue;
      played++;
      if (actual === chord) { correct++; hits++; }
      else if (j - wrongStart + 1 > longest) {
        longest = j - wrongStart + 1;
        mistake = wrongStart;
      }
    }
    let tip = "";
    let focus = from;
    if (longest >= 4) {
      tip = `Zagrano ${detected[mistake]} zamiast ${chord}`;
      focus = start + mistake * hop * tempo;
    } else if (hits < (b - a) / 2 && b - a >= 6) {
      tip = `Sprawdź chwyt ${chord} — słabo słyszalny`;
      const gap = detected.indexOf("", a);
      if (gap >= a && gap < b) focus = start + gap * hop * tempo;
    }

    // Time only a confirmed change between consecutive marked chords.
    // Match the nearest sustained arrival, never an isolated FFT frame.
    const previous = segments[i - 1];
    if (previous?.chord) {
      const left = index(previous.from);
      let offset: number | undefined;
      let prior = 0;
      for (let j = left; j < b; j++) {
        if (detected[j] === previous.chord) prior++;
        else if (detected[j] && detected[j] !== chord) prior = 0;
        if (prior < 2 || detected[j] !== chord || detected[j - 1] === chord ||
            j + 1 >= b || detected[j + 1] !== chord) continue;
        if (offset === undefined || Math.abs(j - a) < Math.abs(offset)) offset = j - a;
      }
      if (offset !== undefined) {
        transitions++;
        if (Math.abs(offset) <= 3) onTime++;
        else {
          tip = `${previous.chord} → ${chord}: ${offset > 0 ? "Za późno" : "Za wcześnie"} o ok. ${Math.abs(offset) * 50} ms`;
          focus = from;
        }
      }
    }
    if (tip) passages.push({ start: Math.max(start, focus - tempo), end: Math.min(end, to + 0.5 * tempo, focus + 4 * tempo), tip });
  }
  if (played < 6) return "unclear";
  return {
    pitch: Math.round(100 * correct / played), coverage: Math.round(100 * played / known),
    timing: transitions ? Math.round(100 * onTime / transitions) : null,
    transitions, chords, passages,
  };
}
