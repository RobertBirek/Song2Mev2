import { grid, quantize, type Score } from "./piano";
import { engrave, type PracticeLayout } from "./pianoNotation";
import { pianoSample } from "./pianoAudio";

export type Range = { first: number; last: number; rate: number };
export type Bars = { starts: number[]; end: number };
export const rates = [0.5, 0.6, 0.7, 0.75, 0.8, 0.9, 1, 1.1, 1.25];

export function preferences(key: string, total: number): Range {
  const initial = { first: 1, last: Math.min(total, 4), rate: 0.75 };
  try {
    const saved = JSON.parse(localStorage.getItem(key) || "null");
    if (
      saved &&
      rates.includes(saved.rate) &&
      Number.isInteger(saved.first) &&
      Number.isInteger(saved.last) &&
      saved.first >= 1 &&
      saved.first <= saved.last &&
      saved.last <= total
    )
      return { first: saved.first, last: saved.last, rate: saved.rate };
  } catch {
    /* Storage is optional on private devices. */
  }
  return initial;
}

// Use the same written attacks and bar boundaries as the editor. Cut notes
// crossing a boundary, and keep the phase of a pickup and all tempo changes.
export function practiceScore(s: Score, bars: Bars, { first, last, rate }: Range) {
  const from = bars.starts[first - 1],
    to = bars.starts[last] ?? bars.end;
  if (!(from < to && first <= last && last <= bars.starts.length && rates.includes(rate)))
    throw Error("Sprawdź zakres taktów i tempo.");
  const clock = grid(s);
  const local = (t: number) => (t - from) / rate;
  const bpm = (s.changes.filter((c) => c.at <= from).at(-1)?.bpm ?? s.bpm) * rate;
  const anchor = clock.seconds(Math.ceil((clock.tick(from) - 1e-6) / (s.beats * 12)) * s.beats * 12);
  const notes = quantize(s, s.notes, s.written)
    .filter((e) => e.end > from + 1e-7 && e.time < to - 1e-7)
    .map(({ n, time, end }) => {
      const start = local(Math.max(from, time));
      return { ...n, time: start, duration: local(Math.min(to, end)) - start };
    });
  const score: Score = {
    ...s,
    start: 0,
    end: local(to),
    notes,
    bpm,
    anchor: local(anchor),
    written: true,
    flags: [],
    changes: s.changes
      .filter((c) => c.at > from && c.at < to)
      .map((c) => ({ at: local(c.at), bpm: c.bpm * rate })),
    pedals: s.pedals
      .filter((p) => p.time < to && p.end > from)
      .map((p) => ({ time: local(Math.max(from, p.time)), end: local(Math.min(to, p.end)) })),
  };
  const practice: PracticeLayout = { first, count: last - first + 1, marks: [] };
  const layout = engrave(score, 0, practice);
  const { tick, seconds } = grid(score);
  const barsInRange = layout.starts.map((t, i) => {
    const begin = Math.round(tick(t));
    const beats = [t];
    for (let b = Math.floor(begin / 12) + 1; b * 12 < begin + score.beats * 12; b++) {
      const at = seconds(b * 12);
      if (at >= (layout.starts[i + 1] ?? score.end) - 1e-6) break;
      beats.push(at);
    }
    return {
      start: t,
      beats,
      number: first + i,
      bpm: score.changes.filter((c) => c.at <= t).at(-1)?.bpm ?? bpm,
    };
  });
  const voices = score.notes.map((n) => {
    const { file, root } = pianoSample(n);
    const end = n.time + n.duration;
    const pedal = score.pedals.find((p) => p.time <= end && p.end > end);
    return {
      time: n.time,
      end,
      release: pedal?.end ?? end,
      hand: n.hand,
      pitch: n.pitch,
      file,
      speed: 2 ** ((n.pitch - root) / 12),
      level: 0.75 * (0.2 + (0.8 * n.velocity) / 127),
    };
  });
  const marks = practice.marks.map(([id, a, b]) => {
    const n = score.notes[layout.ids.get(id)!];
    return { id, a, b, hand: n.hand };
  });
  return { score, xml: layout.xml, marks, bars: barsInRange, voices };
}
export type Practice = ReturnType<typeof practiceScore>;
