import { appendWindow, riffSamples, type RiffNote, type Bounds } from "./riffs";
import { detectBeat, detectTempoMap, type TempoChange } from "./beat";
import { bestKey } from "./harmony";

export type Variant = "faithful" | "medium" | "easy";
export type Attack = { time: number; duration: number; pitch: number; velocity: number; confidence: number };
export type Note = Attack & {
  id: string;
  hand: number;
  voice: number;
  originalTime: number;
  originalDuration: number;
};
export type Detection = { engine?: "crnn" | "basic"; notes: Attack[]; pedals: { time: number; end: number }[] };
export type Flag = Pick<Note, "time" | "pitch"> & {
  reason: "span" | "removed" | "held" | "weak" | "rhythm" | "noise";
};
export type Timing = Bounds & {
  bpm: number;
  beats: number;
  anchor: number;
  changes: TempoChange[];
  division: number;
};
export type Score = Timing &
  Omit<Detection, "notes"> & {
    notes: Note[];
    key: string;
    uncertain: boolean;
    flags: Flag[];
    chords: boolean;
    written?: boolean;
  };
export function makeNote(n: Attack, id: string, hand = 1): Note {
  return { ...n, id, hand, voice: 1, originalTime: n.time, originalDuration: n.duration };
}
export function archive(s: Score): Score {
  return {
    ...s,
    flags: [],
    key: "",
    uncertain: true,
    pedals: [],
    chords: false,
    notes: s.notes.map((n, i) => makeNote({ ...n, velocity: 80, confidence: 1 }, "v1-" + i, n.hand)),
  };
}
export async function analyze(
  audio: AudioBuffer,
  range: Bounds,
  signal: AbortSignal,
  progress: (p: string) => void,
): Promise<Detection> {
  const found: RiffNote[] = [];
  for (let start = range.start; start < range.end; start += 24) {
    const end = Math.min(start + 24, range.end);
    const bounds = { start: Math.max(range.start, start - 2), end: Math.min(range.end, end + 2) };
    progress(
      `Analiza pianina · ${1 + Math.round((start - range.start) / 24)} / ${Math.ceil((range.end - range.start) / 24)}`,
    );
    const samples = await riffSamples(audio, bounds);
    signal.throwIfAborted();
    const notes = await new Promise<RiffNote[]>((resolve, reject) => {
      const worker = new Worker(new URL("./riffs.worker.ts", import.meta.url), { type: "module" });
      const abort = () => {
        worker.terminate();
        reject(signal.reason);
      };
      signal.addEventListener("abort", abort);
      const close = () => {
        worker.terminate();
        signal.removeEventListener("abort", abort);
      };
      worker.onmessage = ({ data }) => {
        close();
        data.notes ? resolve(data.notes) : reject(Error(data.error));
      };
      worker.onerror = () => {
        close();
        reject(Error("Błąd analizy pianina."));
      };
      worker.postMessage({ samples, bounds, instrument: "piano", full: true }, [samples.buffer]);
    });
    appendWindow(found, notes, { start, end });
    if (found.length > 20000) throw Error("Ponad 20 000 nut. Wybierz krótszy fragment.");
  }
  const notes = found
    .filter((n) => n.duration >= 0.035 && n.pitch >= 21 && n.pitch <= 108)
    .map((n) => {
      const { confidence, velocity } = n as RiffNote & Attack;
      return { time: n.time, pitch: n.pitch, duration: n.duration, confidence, velocity };
    });
  return { notes, pedals: [] };
}

export async function pulse(audio: AudioBuffer, drums: AudioBuffer | undefined, signal: AbortSignal) {
  const source = drums ?? audio;
  const tempo = (await detectTempoMap(source, signal)) ?? detectBeat(source) ?? detectBeat(audio);
  return {
    bpm: tempo?.bpm ?? 120,
    anchor: tempo?.anchor ?? 0,
    changes: tempo && "changes" in tempo ? (tempo.changes as TempoChange[]) : [],
  };
}

// A continuous beat axis keeps sustained notes intact across tempo markers.
export function grid(t: Timing) {
  let at = 0,
    bpm = t.bpm,
    beat = 0;
  const parts = [{ at, bpm, beat }];
  for (const c of t.changes) {
    beat += ((c.at - at) * bpm) / 60;
    at = c.at;
    bpm = c.bpm;
    parts.push({ at, bpm, beat });
  }
  const reverse = parts.slice().reverse();
  function position(time: number) {
    const c = reverse.find((c) => c.at <= time) ?? parts[0];
    return c.beat + ((time - c.at) * c.bpm) / 60;
  }
  const origin = position(t.anchor);
  const tick = (time: number) => (position(time) - origin) * 12;
  const seconds = (tick: number) => {
    const b = tick / 12 + origin;
    const c = reverse.find((c) => c.beat <= b) ?? parts[0];
    return c.at + ((b - c.beat) * 60) / c.bpm;
  };
  return { tick, seconds };
}

function meter(notes: Attack[], tempo: Pick<Timing, "bpm" | "anchor" | "changes">, end: number) {
  const accents = new Map<number, number>();
  for (const n of notes) {
    if (n.time >= (tempo.changes[0]?.at ?? end)) break;
    const beat = ((n.time - tempo.anchor) * tempo.bpm) / 60;
    if (Math.abs(Math.round(beat) - beat) < 0.18) {
      const index = Math.round(beat);
      accents.set(index, (accents.get(index) ?? 0) + n.velocity * (n.pitch < 57 ? 1.6 : 1));
    }
  }
  let beats = 4,
    phase = 0,
    best = -1;
  for (const m of [4, 3, 2]) {
    const bins = Array<number>(m).fill(0);
    for (const [i, weight] of accents) bins[((i % m) + m) % m] += weight;
    const contrast = (Math.max(...bins) * m) / (bins.reduce((x, y) => x + y, 0) || 1);
    const score = contrast * (m === 4 ? 1.1 : m === 2 ? 0.96 : 1);
    if (score > best) {
      best = score;
      beats = m;
      phase = bins.indexOf(Math.max(...bins));
    }
  }
  const anchor = tempo.anchor + (phase * 60) / tempo.bpm;
  return { beats, anchor: anchor < end ? anchor : 0 };
}

export function silenceGate(audio: AudioBuffer) {
  const levels = new Float32Array(Math.ceil(audio.duration * 20));
  const size = audio.sampleRate / 20;
  for (let ch = 0; ch < audio.numberOfChannels; ch++) {
    const samples = audio.getChannelData(ch);
    for (let i = 0; i < levels.length; i++) {
      let power = 0;
      for (let j = Math.floor(i * size); j < Math.min(samples.length, (i + 1) * size); j += 4)
        power += samples[j] ** 2;
      levels[i] = Math.max(levels[i], Math.sqrt((power * 4) / size));
    }
  }
  const sorted = levels.slice().sort(),
    floor = Math.max(0.00001, sorted[Math.floor(sorted.length * 0.95)] * 0.012, sorted[sorted.length - 1] * 0.001);
  return (time: number) =>
    levels.subarray(Math.floor(time * 20), Math.floor(time * 20) + 3).some((x) => x >= floor);
}

function span(notes: Note[]) {
  if (!notes.length) return 0;
  const pitches = notes.map((n) => n.pitch);
  return Math.max(...pitches) - Math.min(...pitches);
}

export function voices(notes: Note[]) {
  for (const hand of [1, 2]) {
    const lanes: Note[] = [];
    for (const n of notes
      .filter((n) => n.hand === hand)
      .sort((a, b) => a.time - b.time || b.duration - a.duration)) {
      let lane = lanes.findIndex(
        (p) => Math.abs(p.time - n.time) < 1e-6 && Math.abs(p.duration - n.duration) < 1e-6,
      );
      if (lane < 0) lane = lanes.findIndex((p) => p.time + p.duration <= n.time + 1e-6);
      if (lane < 0) lane = lanes.length;
      n.voice = lane + 1;
      lanes[lane] = n;
    }
  }
  return notes;
}

// The simplified performance already carries its written rhythm. A second attack
// must get its own slot even if both attacks rounded to the same tick.
export function quantize(t: Timing, notes: Note[], written = false) {
  const { tick, seconds } = grid(t),
    unit = 12 / t.division;
  const first = Math.ceil(tick(t.start) - 1e-6),
    last = Math.floor(tick(t.end) + 1e-6);
  const groups = new Map<number, Set<number>>();
  for (const n of notes) {
    const b = tick(n.time) / 12,
      f = b - Math.floor(b);
    if (Math.abs(f - 1 / 3) < 0.045 || Math.abs(f - 2 / 3) < 0.045) {
      const key = Math.floor(b);
      if (!groups.has(key)) groups.set(key, new Set());
      groups.get(key)!.add(Math.round(f * 3));
    }
  }
  function snap(value: number) {
    // Re-snapping shortened releases and displaced reattacks would
    // recreate unplayable stretches in the printed simplified version.
    if (written && Math.abs(value - Math.round(value)) < 1e-5) return Math.round(value);
    const step = t.division === 4 && groups.get(Math.floor(value / 12))?.size === 2 ? 4 : unit;
    return Math.round(value / step) * step;
  }
  const order = notes.map((n, i) => ({ n, i })).sort((a, b) => a.n.time - b.n.time);
  const prev = new Map<number, { a: number; b: number }>();
  const result = order.map(({ n, i }) => {
    const prior = prev.get(n.pitch);
    let a = Math.max(first, Math.min(last - 1, snap(tick(n.time))));
    if (prior) {
      if (a <= prior.a) a = prior.a + Math.max(1, Math.min(3, last - 1 - prior.a));
      prior.b = Math.min(prior.b, a);
    }
    const b = Math.max(a + 1, Math.min(last, Math.max(a + (written ? 1 : unit), snap(tick(n.time + n.duration)))));
    const item = { n, i, a, b };
    prev.set(n.pitch, item);
    return item;
  });
  return result.map(({ n, i, a, b }) => ({
    n,
    i,
    a,
    b,
    time: Math.max(t.start, seconds(a)),
    end: Math.min(t.end, seconds(b)),
  }));
}

export function arrange(detected: Detection, timing: Timing, variant: Variant, noise: Flag[] = []): Score {
  const easy = variant === "easy",
    faithful = variant === "faithful";
  const limit = easy ? 10 : 12,
    fingers = easy ? 2 : 5;
  const t = { ...timing, division: easy ? 2 : 4 };
  const notes: Note[] = [],
    flags = [...noise],
    chroma = new Float64Array(12);
  const flag = (n: Note, reason: Flag["reason"]) => flags.push({ time: n.time, pitch: n.pitch, reason });
  const groups = new Map<number, Note[]>();
  const all = detected.notes.map((n, i) => makeNote(n, "k" + i));
  // The CRNN onset score and the Basic Pitch amplitude are different
  // quantities. Preserve uncertain attacks in the faithful transcription.
  const confident = all.filter((n) => n.confidence >= (easy ? 0.55 : 0.45));
  const thin = !faithful && detected.engine === "crnn" && confident.length > 0;
  if (thin) for (const n of all) if (n.confidence < (easy ? 0.55 : 0.45)) flag(n, "removed");
  const input = thin ? confident : all;
  for (const { n, a, time, end } of quantize(t, input)) {
    chroma[n.pitch % 12] += n.duration * n.velocity;
    if (!faithful) {
      if (end <= time) {
        flag(n, "removed");
        continue;
      }
      if (Math.abs(time - n.time) > 0.045) flag(n, "rhythm");
      n.time = time;
      n.duration = end - time;
    }
    if (!groups.has(a)) groups.set(a, []);
    groups.get(a)!.push(n);
  }
  const centers = [68, 48];
  let held: Note[] = [];
  for (const batch of [...groups.entries()].sort((a, b) => a[0] - b[0]).map((e) => e[1])) {
    const now = Math.min(...batch.map((n) => n.time));
    held = held.filter((n) => n.time + n.duration > now + 0.000001);
    batch.sort((a, b) => a.pitch - b.pitch);
    // Keep the outside pitches first. Try every split of the chord between
    // hands, discounting leaps, releases and wide stretches in that order.
    function choose(chord: Note[]) {
      let best = Infinity,
        split = 0;
      for (let i = 0; i <= chord.length; i++) {
        let cost = 0;
        for (const [h, part] of [chord.slice(i), chord.slice(0, i)].entries()) {
          if (!part.length) continue;
          const center = (part[0].pitch + part.at(-1)!.pitch) / 2;
          const all = part.concat(held.filter((n) => n.hand === h + 1));
          const excess = Math.max(0, span(part) - limit) + Math.max(0, part.length - fingers) * 5;
          cost +=
            excess * 1000 +
            Math.abs(center - centers[h]) * 0.6 +
            Math.abs(center - (h ? 48 : 68)) * 0.7 +
            Math.max(0, span(all) - limit) * 8 +
            Math.max(0, all.length - fingers) * 16 +
            span(part) * 0.6;
        }
        if (cost < best) {
          best = cost;
          split = i;
        }
      }
      return [chord.slice(split), chord.slice(0, split)];
    }
    const fits = (part: Note[]) => span(part) <= limit && part.length <= fingers;
    let parts = choose(batch);
    if (!faithful && !parts.every(fits)) {
      const retained = [batch[0], batch.at(-1)!];
      for (const n of batch.slice(1, -1).sort((a, b) => b.velocity * b.confidence - a.velocity * a.confidence)) {
        const candidate = [...retained, n].sort((a, b) => a.pitch - b.pitch);
        if (choose(candidate).every(fits)) retained.splice(0, retained.length, ...candidate);
        else flag(n, "removed");
      }
      parts = choose(retained);
    }
    for (const [i, part] of parts.entries()) {
      if (!part.length) continue;
      const active = held.filter((n) => n.hand === i + 1).sort((a, b) => b.velocity - a.velocity);
      const together = [...part];
      for (const old of active) {
        if (!faithful && (!fits([...together, old]) || part.some((n) => n.pitch === old.pitch))) {
          old.duration = now - old.time;
          flag(old, "held");
        } else together.push(old);
      }
      if (!fits(together)) flag(part[0], "span");
      centers[i] = (part[0].pitch + part.at(-1)!.pitch) / 2;
      for (const n of part) {
        n.hand = i + 1;
        if (n.confidence < 0.45) flag(n, "weak");
        notes.push(n);
        held.push(n);
      }
    }
  }
  flags.sort((a, b) => a.time - b.time);
  return {
    ...t,
    ...bestKey(chroma),
    flags,
    chords: false,
    written: !faithful,
    pedals: faithful ? detected.pedals : [],
    notes: voices(notes.sort((a, b) => a.time - b.time || a.pitch - b.pitch)),
  };
}

export async function arrangements(
  audio: AudioBuffer,
  drums: AudioBuffer | undefined,
  range: Bounds,
  raw: Detection,
  signal: AbortSignal,
) {
  const tempo = await pulse(audio, drums, signal);
  const audible = silenceGate(audio);
  const noise: Flag[] = [];
  const notes = raw.notes.filter((n) => {
    if (audible(n.time)) return true;
    noise.push({ time: n.time, pitch: n.pitch, reason: "noise" });
    return false;
  });
  if (!notes.length) throw Error("Nie wykryto nut. Sprawdź nagranie pianina.");
  const t = { start: range.start, end: range.end, ...tempo, ...meter(notes, tempo, range.end), division: 4 };
  const create = (v: Variant) => arrange({ ...raw, notes }, t, v, noise);
  return { medium: create("medium"), faithful: create("faithful"), easy: create("easy") };
}
