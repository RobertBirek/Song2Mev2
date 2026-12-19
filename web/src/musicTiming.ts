import type { LyricWord } from "./KaraokePanel";
import { beatTimes, type Rhythm } from "./beat";

// 10 ms RMS frames. Keep opposite-phase channels from cancelling each other.
export function envelope(audio: AudioBuffer) {
  const levels = new Float32Array(Math.ceil(audio.duration * 100));
  const stride = Math.max(1, Math.floor(audio.sampleRate / 12000));
  for (let channel = 0; channel < audio.numberOfChannels; channel++) {
    const data = audio.getChannelData(channel);
    for (let i = 0; i < levels.length; i++) {
      const start = Math.round(i * audio.sampleRate / 100);
      const end = Math.min(data.length, Math.round((i + 1) * audio.sampleRate / 100));
      let sum = 0;
      for (let j = start; j < end; j += stride) sum += data[j] ** 2;
      if (end > start) levels[i] = Math.max(levels[i], Math.sqrt(sum / Math.ceil((end - start) / stride)));
    }
  }
  return levels;
}

// Detect a consistent time offset from independent phrase attacks. Each
// phrase gets at most one vote per lag, even with multiple onsets nearby.
function phraseOffset(words: LyricWord[], levels: Float32Array, duration: number) {
  const radius = 150; // centiseconds
  const scores = new Float32Array(2 * radius + 1);
  let attacks = 0;
  if (words.some((w, i) => !(w.start >= 0 && w.start < w.end && w.end <= duration)
    || (i && words[i - 1].end > w.start))) return 0;
  for (const [i, word] of words.entries()) {
    if (i && word.start - words[i - 1].end < .3) continue;
    attacks++;
    const center = Math.round(word.start * 100);
    const votes = new Float32Array(scores.length);
    for (const frame of crossings(levels, center, radius, 1)) {
      const lag = frame - center + radius;
      for (let j = Math.max(0, lag - 9); j <= Math.min(scores.length - 1, lag + 9); j++) {
        votes[j] = Math.max(votes[j], 1 - Math.abs(j - lag) / 10);
      }
    }
    for (let j = 0; j < scores.length; j++) scores[j] += votes[j];
  }
  const best = Math.max(...scores), index = scores.indexOf(best);
  if (attacks < 3 || best < Math.max(2.4, attacks * .6) || Math.abs(index - radius) < 5) return 0;
  // Periodic or conflicting matches are ambiguous. Keep the local editor.
  if (scores.some((score, j) => Math.abs(index - j) >= 20 && score >= best * .75)) return 0;
  const offset = (index - radius) / 100;
  return words[0].start + offset >= 0 && words.at(-1)!.end + offset <= duration ? offset : 0;
}

// A sustained transition between quiet and singing. The threshold is
// relative to the local peak, with a floor to ignore separation residue.
function crossings(levels: Float32Array, center: number, radius: number, direction: 1 | -1) {
  const low = Math.max(7, center - radius), high = Math.min(levels.length - 8, center + radius);
  const frames: number[] = [];
  let peak = 0;
  for (let i = low; i <= high; i++) peak = Math.max(peak, levels[i]);
  if (peak < .008) return frames;
  for (let i = low; i <= high; i++) {
    const first = direction === 1 ? i : i - 1;
    if (levels[first] < peak * .10 || levels[first - direction] >= peak * .10) continue;
    let quiet = 0, loud = Infinity;
    for (let j = 0; j < 4; j++) {
      quiet = Math.max(quiet, levels[first - direction * (j + 4)]);
      loud = Math.min(loud, levels[first + direction * (j + 2)]);
    }
    if (loud >= peak * .12 && quiet <= Math.min(peak * .08, loud * .3)) frames.push(i);
  }
  return frames;
}

export function alignVocals(audio: AudioBuffer, words: LyricWord[]) {
  const levels = envelope(audio);
  const offset = phraseOffset(words, levels, audio.duration);
  const shifted = offset ? words.map(w => ({
    ...w, start: +(w.start + offset).toFixed(6), end: +(w.end + offset).toFixed(6),
  })) : words;

  function boundary(time: number, direction: 1 | -1) {
    let best = time, distance = Infinity;
    for (const frame of crossings(levels, Math.round(time * 100), 25, direction)) {
      const delta = Math.abs(frame / 100 - time);
      if (delta < distance && delta <= .25) { best = frame / 100; distance = delta; }
    }
    return distance < .015 ? time : best;
  }

  const adjusted = shifted.map((word, i) => {
    const before = shifted[i - 1], after = shifted[i + 1];
    let start = boundary(word.start, 1), end = boundary(word.end, -1);
    // A collision on one side must not discard a valid edit on the other.
    if (before && Math.min(start, word.start) < before.end) start = word.start;
    if (after && Math.max(end, word.end) > after.start) end = word.end;
    if (end - start < .06 || (start === word.start && end === word.end)) return word;
    return { ...word, start, end };
  }).map((word, i, edits) =>
    (edits[i - 1]?.end > word.start || edits[i + 1]?.start < word.end) ? shifted[i] : word);
  return { adjusted, offset };
}

export type Stroke = { direction: "↓" | "↑"; accent: boolean };

// Detect attacks from the isolated guitar. A down/up motion is a suggested
// eighth-note picking pattern, not a measurement of the player's hand.
export function detectStrokes(levels: Float32Array, rhythm: Rhythm, ticks = beatTimes(rhythm, levels.length / 100, 2)) {
  const { beats } = rhythm;
  const strokes = new Map<number, Stroke>();
  if (!ticks.length) return strokes;
  const attacks = new Map<number, number>();
  const peaks = new Map<number, number>();
  let cursor = 0;
  let onset = -1;
  for (let i = 0; i < levels.length - 1; i++) {
    const energy = Math.min(levels[i], levels[i + 1]);
    const baseline = ((levels[i - 1] ?? 0) + (levels[i - 2] ?? 0) + (levels[i - 3] ?? 0)) / 3;
    if (energy < .006 || energy < baseline * 1.65) { onset = -1; continue; }
    // Quantize a run of attack frames once, keeping its strongest frame for the accent.
    if (onset < 0) onset = i;
    const time = onset / 100;
    while (cursor + 1 < ticks.length && ticks[cursor + 1].time - time <= time - ticks[cursor].time) cursor++;
    const { slot: index, bpm, time: at } = ticks[cursor];
    if (Math.abs(time - at) > Math.min(.09, 30 / bpm * .45)) continue;
    const bar = Math.floor(index / (beats * 2));
    const strength = energy - baseline;
    attacks.set(index, Math.max(attacks.get(index) ?? 0, strength));
    peaks.set(bar, Math.max(peaks.get(bar) ?? 0, strength));
  }
  for (const [index, strength] of attacks) {
    const relative = strength / peaks.get(Math.floor(index / (beats * 2)))!;
    if (relative >= .15) strokes.set(index, { direction: index % 2 ? "↑" : "↓", accent: relative >= .8 });
  }
  return strokes;
}
