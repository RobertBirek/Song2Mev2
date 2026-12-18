import type { Buffers } from "./audio";
import { beatTimes, tempoAt, type Rhythm } from "./beat";

export type Section = { name: string; start: number; end: number };

// Compare the instrumentation as well as loudness. A quiet stem shouldn't
// dominate the comparison just because it doubles from a near-silent level.
function distance(a: number[], b: number[]) {
  const scale = Math.max(0.005, Math.hypot(...a), Math.hypot(...b));
  return Math.hypot(...a.map((level, i) => level - b[i])) / scale;
}

function average(bars: number[][], from: number, to: number) {
  return bars[from].map((_, i) => {
    let total = 0;
    for (let j = from; j < to; j++) total += bars[j][i];
    return total / (to - from);
  });
}

export function detectSections(buffers: Buffers, rhythm: Rhythm): Section[] {
  const tracks = [buffers.vocals ?? buffers.a_vocals, buffers.guitar, buffers.drums ?? buffers.a_drums,
    buffers.bass ?? buffers.a_bass, buffers.other ?? buffers.a_other, buffers.piano, buffers.instrumental];
  const duration = tracks[0]?.duration ?? 0;
  const edges = [0];
  // Merge short pickups and tails, keeping explicit tempo boundaries.
  for (const { time, accent, change } of beatTimes(rhythm, duration)) {
    if (!accent) continue;
    const bar = rhythm.beats * 60 / tempoAt(rhythm, time);
    if (change || (time >= bar / 2 && time < duration - bar / 2)) edges.push(time);
  }
  edges.push(duration);
  if (edges.length < 5) return [];

  const channels = tracks.map(track => track && Array.from({ length: track.numberOfChannels },
    (_, i) => track.getChannelData(i)));
  const bars = edges.slice(1).map((end, i) => tracks.map((track, j) => {
    if (!track) return 0;
    const from = Math.round(edges[i] * track.sampleRate);
    const to = Math.min(track.length, Math.round(end * track.sampleRate));
    let energy = 0, count = 0;
    for (const data of channels[j]!) {
      // Measure every phase: a fixed stride can lock onto a sustained tone.
      for (let k = from; k < to; k++) energy += data[k] * data[k];
      count += Math.max(0, to - from);
    }
    return Math.sqrt(energy / Math.max(1, count));
  }));

  // Prefer peaks in the contrast between two bars on either side of a cut.
  const contrast = bars.map((_, i) => i < 2 || i + 2 > bars.length ? 0 :
    distance(average(bars, i - 2, i), average(bars, i, i + 2)));
  const cuts = [0];
  for (let i = 2; i <= bars.length - 2; i++) {
    if (contrast[i] > 0.32 && contrast[i] > contrast[i - 1] && contrast[i] >= contrast[i + 1] &&
        distance(bars[i - 1], bars[i]) > 0.2) cuts.push(i);
  }
  if (cuts.length === 1) return [];
  cuts.push(bars.length);
  const parts = cuts.slice(1).map((end, i) => ({
    start: edges[cuts[i]], end: edges[end], levels: average(bars, cuts[i], end),
  }));
  const loudest = Math.max(...parts.map(p => Math.hypot(...p.levels)));
  return parts.map(({ start, end, levels }, index) => {
    const [voice, guitar] = levels;
    const level = Math.hypot(...levels);
    const repeated = parts.some((other, j) => Math.abs(index - j) > 1 &&
      distance(levels, other.levels) < 0.25);
    let name = `Część ${index + 1}`;
    if (level > 0.005 && voice < level * 0.12) {
      if (!index) name = "Intro";
      else if (guitar > level * 0.65) name = "Solo";
    } else if (level > 0.005 && voice > level * 0.2 && repeated) {
      name = level >= loudest * 0.8 ? "Refren" : "Zwrotka";
    }
    return { start, end, name };
  });
}
