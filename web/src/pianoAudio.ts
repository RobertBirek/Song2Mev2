import { beatTimes, tempoAt } from "./beat";
import type { Note, Score } from "./piano";

const cache = new Map<string, Promise<AudioBuffer>>();
export function pianoSample(n: Note) {
  const root = 3 * Math.round(n.pitch / 3);
  return { root, file: "/piano/" + root + "-" + (n.velocity >= 72 ? "11" : "5") + ".mp3" };
}
async function load(ctx: AudioContext, name: string) {
  if (!cache.has(name))
    cache.set(
      name,
      fetch(name)
        .then((r) => {
          if (!r.ok) throw Error("Nie udało się pobrać próbek pianina.");
          return r.arrayBuffer();
        })
        .then((data) => ctx.decodeAudioData(data))
        .catch((e) => {
          cache.delete(name);
          throw e;
        }),
    );
  return cache.get(name)!;
}

type Practice = {
  score: Score;
  original?: AudioBuffer;
  rate: number;
  hand: number;
  from: number;
  to: number;
  loop: boolean;
  countIn: boolean;
  click: boolean;
  start: number;
};
export async function play(
  ctx: AudioContext,
  opts: Practice,
  update: (at: number, beats: number) => void,
  finish: () => void,
) {
  const { score: s, original, rate, hand, from, to, loop, click } = opts;
  const active = () => ctx.state !== "closed";
  const out = ctx.createGain();
  out.gain.value = original ? 1 : 0.75;
  out.connect(ctx.destination);
  let destination: AudioNode = out,
    latency = 0;
  const notes = s.notes.filter((n) => (!hand || n.hand === hand) && n.time < to).sort((a, b) => a.time - b.time);
  const loaded = new Map<string, AudioBuffer>();
  if (!original) {
    const files = [...new Set(notes.filter((n) => n.time + n.duration >= from).map((n) => pianoSample(n).file))];
    // Avoid dozens of simultaneous decoders on phones.
    await Promise.all(
      Array.from({ length: 4 }, async () => {
        while (files.length && active()) {
          const name = files.pop()!;
          loaded.set(name, await load(ctx, name));
        }
      }),
    );
  } else if (rate !== 1) {
    if (!ctx.audioWorklet) throw Error("Zmiana tempa wymaga obsługi AudioWorklet.");
    const { default: createStretch } = await import("signalsmith-stretch");
    const stretch = await createStretch(ctx);
    await stretch.schedule({ active: true, semitones: -12 * Math.log2(rate), tonalityHz: 8000 });
    latency = await stretch.latency();
    stretch.connect(out);
    destination = stretch;
    ctx.addEventListener("statechange", () => {
      if (!active()) stretch.port.close();
    });
  }
  if (!active()) return;
  const rhythm = { ...s, grid: true, snap: false, click: true };
  const clicks = click ? beatTimes(rhythm, to) : [];
  function pulse(at: number, accent: boolean) {
    const osc = ctx.createOscillator(),
      gain = ctx.createGain();
    osc.frequency.value = accent ? 1280 : 880;
    gain.gain.setValueAtTime(0.14, at).exponentialRampToValueAtTime(0.0001, at + 0.05);
    osc.connect(gain).connect(ctx.destination);
    osc.start(at);
    osc.stop(at + 0.055);
  }
  const first = opts.start >= from && opts.start < to ? opts.start : from;
  const period = 60 / tempoAt(rhythm, first) / rate;
  let begin = ctx.currentTime + latency + 0.06 + (opts.countIn ? s.beats * period : 0);
  if (opts.countIn) for (let i = 0; i < s.beats; i++) pulse(begin - (s.beats - i) * period, !i);
  function lap(at: number, left: number) {
    const end = at + (to - left) / rate;
    if (original) {
      const src = ctx.createBufferSource();
      src.buffer = original;
      src.playbackRate.value = rate;
      src.connect(destination);
      src.start(at - latency, left);
      src.stop(end - latency);
    } else {
      for (const n of notes) {
        if (n.time + n.duration <= left) continue;
        const { root, file } = pianoSample(n),
          buffer = loaded.get(file);
        if (!buffer) continue;
        const src = ctx.createBufferSource(),
          g = ctx.createGain();
        const speed = 2 ** ((n.pitch - root) / 12);
        const onset = at + (n.time - left) / rate;
        const start = Math.max(at, onset),
          release = onset + n.duration / rate;
        const pedal = s.pedals.find((p) => p.time <= n.time + n.duration && p.end > n.time + n.duration);
        const until = Math.min(end, pedal ? at + (pedal.end - left) / rate : release);
        const offset = (start - onset) * speed;
        if (offset >= buffer.duration) continue;
        src.buffer = buffer;
        src.playbackRate.value = speed;
        const level = 0.2 + (0.8 * n.velocity) / 127;
        g.gain.setValueAtTime(level, start);
        g.gain.setTargetAtTime(0.00001, Math.max(start, until), 0.047);
        src.connect(g).connect(out);
        src.start(start, offset);
        src.stop(Math.min(end, until + 0.25));
      }
    }
    for (const c of clicks) if (c.time >= left && c.time < to) pulse(at + (c.time - left) / rate, c.accent);
    return end;
  }
  let end = lap(begin, first),
    next = end,
    left = first;
  const frame = () => {
    if (!active()) return;
    const now = ctx.currentTime;
    if (loop && next === end && end - now < 0.24 + latency) next = lap(end, from);
    if (now >= end) {
      if (!loop) {
        finish();
        return;
      }
      begin = end;
      end = next;
      left = from;
    }
    update(
      left + Math.max(0, now - begin) * rate,
      opts.countIn ? Math.max(0, Math.min(s.beats, Math.ceil((begin - now) / period))) : 0,
    );
    requestAnimationFrame(frame);
  };
  frame();
}
