import type { LyricWord } from "./KaraokePanel";
import type { Rhythm } from "./beat";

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

// Snap only to sustained transitions between silence and singing near an
// existing boundary. Continuous singing gives no reliable word boundary.
export function alignVocals(audio: AudioBuffer, words: LyricWord[]) {
  const levels = envelope(audio);
  function boundary(time: number, direction: 1 | -1) {
    const center = Math.round(time * 100);
    const low = Math.max(7, center - 25), high = Math.min(levels.length - 8, center + 25);
    let peak = 0;
    for (let i = low; i <= high; i++) peak = Math.max(peak, levels[i]);
    if (peak < .008) return time;
    let best = time, distance = Infinity;
    for (let i = low; i <= high; i++) {
      const first = direction === 1 ? i : i - 1;
      // Allow a soft attack to build over 30 ms, but require a single
      // threshold crossing so we don't trim the start of a loud vowel.
      if (levels[first] < peak * .10 || levels[first - direction] >= peak * .10) continue;
      let quiet = 0, loud = Infinity;
      for (let j = 0; j < 4; j++) {
        quiet = Math.max(quiet, levels[first - direction * (j + 4)]);
        loud = Math.min(loud, levels[first + direction * (j + 2)]);
      }
      if (loud < peak * .12 || quiet > Math.min(peak * .08, loud * .3)) continue;
      const delta = Math.abs(i / 100 - time);
      if (delta < distance && delta <= .25) { best = i / 100; distance = delta; }
    }
    return distance < .015 ? time : best;
  }
  return words.map((word, i) => {
    const before = words[i - 1], after = words[i + 1];
    const start = boundary(word.start, 1), end = boundary(word.end, -1);
    if (end - start < .06 || (before && Math.min(start, word.start) < before.end)
      || (after && Math.max(end, word.end) > after.start)) return word;
    if (start === word.start && end === word.end) return word;
    return { ...word, start, end };
  }).map((word, i, adjusted) =>
    (adjusted[i - 1]?.end > word.start || adjusted[i + 1]?.start < word.end) ? words[i] : word);
}

export type Stroke = { direction: "↓" | "↑"; accent: boolean };

// Detect attacks from the isolated guitar. A down/up motion is a suggested
// eighth-note picking pattern, not a measurement of the player's hand.
export function detectStrokes(levels: Float32Array, { bpm, anchor, beats }: Rhythm) {
  const step = 30 / bpm;
  const attacks = new Map<number, number>();
  const peaks = new Map<number, number>();
  for (let i = 0; i < levels.length - 1; i++) {
    const energy = Math.min(levels[i], levels[i + 1]);
    const baseline = ((levels[i - 1] ?? 0) + (levels[i - 2] ?? 0) + (levels[i - 3] ?? 0)) / 3;
    if (energy < .006 || energy < baseline * 1.65) continue;
    const index = Math.round((i / 100 - anchor) / step);
    if (Math.abs(i / 100 - anchor - index * step) > Math.min(.09, step * .45)) continue;
    const bar = Math.floor(index / (beats * 2));
    const strength = energy - baseline;
    attacks.set(index, Math.max(attacks.get(index) ?? 0, strength));
    peaks.set(bar, Math.max(peaks.get(bar) ?? 0, strength));
  }
  const strokes = new Map<number, Stroke>();
  for (const [index, strength] of attacks) {
    const relative = strength / peaks.get(Math.floor(index / (beats * 2)))!;
    if (relative >= .15) strokes.set(index, { direction: index % 2 ? "↑" : "↓", accent: relative >= .8 });
  }
  return strokes;
}
