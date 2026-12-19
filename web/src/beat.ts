export type TempoChange = { at: number; bpm: number };

export type Rhythm = {
  changes?: TempoChange[];
  bpm: number;
  beats: number;
  anchor: number;
  grid: boolean;
  snap: boolean;
  click: boolean;
};

export const defaultRhythm: Rhythm = { bpm: 120, beats: 4, anchor: 0, grid: false, click: false, snap: false };

export function tempoAt(rhythm: Rhythm, time: number) {
  let bpm = rhythm.bpm;
  for (const change of rhythm.changes ?? []) {
    if (change.at > time) break;
    bpm = change.bpm;
  }
  return bpm;
}

// The first anchor can lie inside the opening passage. Each subsequent
// change starts a new bar and ends the preceding grid at that instant.
// Slot numbers skip the unused part of a truncated bar, including on the eighth-note grid.
export function beatTimes(rhythm: Rhythm, duration: number, division: 1 | 2 = 1) {
  const ticks: { time: number; accent: boolean; change: boolean; slot: number; bpm: number }[] = [];
  const slotsPerBar = rhythm.beats * division;
  const passages = [{ at: 0, bpm: rhythm.bpm }, ...(rhythm.changes ?? [])];
  passages.forEach(({ at, bpm }, index) => {
    const end = Math.min(duration, passages[index + 1]?.at ?? duration);
    if (at >= end - 1e-8) return;
    const anchor = index ? at : rhythm.anchor;
    const step = 60 / bpm / division;
    // Do not double-trigger nearly coincident beats at a tempo boundary.
    if (index && ticks.length && at - ticks[ticks.length - 1].time < .08) ticks.pop();
    const previous = ticks.at(-1);
    const firstBar = previous ? Math.max(0, Math.floor(previous.slot / slotsPerBar) + 1) : 0;
    for (let n = Math.ceil((at - anchor) / step - 1e-8); ; n++) {
      const time = Math.max(at, anchor + n * step);
      if (time >= end - 1e-8) break;
      ticks.push({ time, bpm, slot: firstBar * slotsPerBar + n,
        accent: n % slotsPerBar === 0, change: index > 0 && n === 0 });
    }
  });
  return ticks;
}

export function snapBar(time: number, rhythm: Rhythm, duration: number) {
  let nearest = time < duration / 2 ? 0 : duration;
  for (const tick of beatTimes(rhythm, duration)) {
    if (tick.accent && Math.abs(time - tick.time) < Math.abs(time - nearest)) nearest = tick.time;
  }
  return nearest;
}

// Find periodic attacks rather than the pitch of a sustained note.
function attacksIn(buffer: AudioBuffer, seconds: number) {
  const rate = buffer.sampleRate;
  const channels = Array.from({ length: buffer.numberOfChannels }, (_, i) => buffer.getChannelData(i));
  const novelty = new Float32Array(Math.floor(seconds * 100));
  let previous = 0;
  let peak = 0;
  for (let frame = 0; frame < novelty.length; frame++) {
    let energy = 0;
    const end = Math.floor((frame + 1) * rate / 100);
    for (const samples of channels) {
      for (let i = Math.floor(frame * rate / 100); i < end; i += 4) energy += samples[i] ** 2;
    }
    const level = Math.sqrt(energy);
    novelty[frame] = Math.max(0, level - previous);
    peak = Math.max(peak, novelty[frame]);
    previous = Math.max(level, previous * 0.8);
  }
  const hits: number[] = [];
  for (let i = 0; i < novelty.length; i++) {
    if (novelty[i] < Math.max(0.005, peak * 0.12)) continue;
    const last = hits.at(-1);
    if (last !== undefined && i - last < 9) {
      if (novelty[i] > novelty[last]) hits[hits.length - 1] = i;
    } else hits.push(i);
  }
  if (hits.length < 5) return [];

  // Locate the attack inside the 10 ms energy window, including attacks
  // split across two windows. Keep this fine timing for the final fit.
  return hits.map(hit => {
    const start = Math.max(0, hit * 10 - 10);
    let largest = 0, at = hit * 10, last = 0;
    for (let ms = start; ms < hit * 10 + 10; ms++) {
      let energy = 0;
      const end = Math.floor((ms + 1) * rate / 1000);
      for (const channel of channels) {
        for (let i = Math.floor(ms * rate / 1000); i < end; i++) energy += channel[i] ** 2;
      }
      if (energy - last > largest) {
        largest = energy - last;
        at = ms;
      }
      last = energy;
    }
    // Preserve the difference between main attacks and quiet subdivisions.
    return { time: at / 10, weight: (novelty[hit] / peak) ** .85 };
  });
}

export function detectBeat(buffer: AudioBuffer) {
  const result = fitBeat(attacksIn(buffer, Math.min(90, buffer.duration)));
  return result && { bpm: result.bpm, anchor: result.anchor };
}

function fitBeat(attacks: ReturnType<typeof attacksIn>) {
  if (attacks.length < 5) return null;
  // Score a comb of beats against the envelope, rewarding both coverage and precision.
  let best = 0;
  let result = null;
  for (let tenth = 600; tenth <= 1900; tenth++) {
    const period = 60000 / tenth;
    const bins = new Float32Array(100);
    for (const { time, weight } of attacks) {
      const phase = time % period;
      // Phase is circular: a quantized attack just before a beat also votes for phase zero.
      const wrapped = phase < 4 ? phase + period : phase - period;
      for (const center of [phase, wrapped]) {
        for (let i = Math.max(0, Math.ceil(center - 4)); i < period && i < center + 4; i++) {
          bins[i] += weight * (1 - Math.abs(center - i) / 4);
        }
      }
    }
    const count = (attacks[attacks.length - 1].time - attacks[0].time) / period + 1;
    for (let i = 0; i < period; i++) {
      const score = bins[i] / Math.sqrt(attacks.length * count);
      if (score > best) {
        best = score;
        result = { period, anchor: i };
      }
    }
  }
  if (!result || best <= .2) return null;

  // Fit time = anchor + beat * period using only attacks near the winning grid.
  // This keeps phase rounding from accumulating as tempo drift.
  let mass = 0, x = 0, y = 0, xx = 0, xy = 0, matched = 0;
  for (const { time, weight } of attacks) {
    const beat = Math.round((time - result.anchor) / result.period);
    if (Math.abs(time - result.anchor - beat * result.period) > 3) continue;
    matched++;
    mass += weight;
    x += beat * weight;
    y += time * weight;
    xx += beat * beat * weight;
    xy += beat * time * weight;
  }
  const denom = mass * xx - x * x;
  if (matched < 5 || denom <= 0) return null;
  const period = (mass * xy - x * y) / denom;
  const bpm = Math.min(190, Math.max(60, Math.round(60000 / period) / 10));
  const step = 6000 / bpm;
  const phase = ((y - x * step) / mass % step + step) % step;
  return { bpm, score: best, anchor: step - phase < .1 ? 0 : Math.round(phase * 10) / 1000 };
}

// Fit overlapping eight-second windows. Require repeated evidence before
// creating a marker and walk back along the new pulse to its first attack.
export async function detectTempoMap(buffer: AudioBuffer, signal: AbortSignal) {
  const attacks = attacksIn(buffer, buffer.duration);
  if (!attacks.length) return null;
  const changes: TempoChange[] = [];
  let initial: { bpm: number; anchor: number } | null = null;
  let previous: { bpm: number; anchor: number; start: number } | null = null;
  let yieldAt = performance.now() + 16;
  for (let start = 0; start + 6 <= buffer.duration && changes.length < 64; start += 3) {
    if (performance.now() >= yieldAt) {
      await new Promise(resolve => setTimeout(resolve, 0));
      signal.throwIfAborted();
      yieldAt = performance.now() + 16;
    }
    const local = attacks.filter(a => a.time >= start * 100 && a.time < (start + 8) * 100);
    const fit = fitBeat(local.map(a => ({ ...a, time: a.time - start * 100 })));
    if (!fit || fit.score < .35) { previous = null; continue; }
    const last = previous;
    previous = { start, ...fit };
    if (!last || Math.abs(fit.bpm - last.bpm) > last.bpm * .02) continue;
    const bpm = last.bpm;
    const step = 60 / bpm;
    const origin = last.start + last.anchor;
    if (!initial) {
      initial = { bpm, anchor: Math.round(origin % step * 1000) / 1000 };
      continue;
    }
    const current = changes.at(-1)?.bpm ?? initial.bpm;
    if (Math.abs(bpm - current) < .05 * current) continue;
    const lower = Math.max((changes.at(-1)?.at ?? 0) + 4, last.start - 6);
    let first = null, run = 0;
    for (let at = origin + Math.round(7 / step) * step; at >= lower; at -= step) {
      const hit = attacks.find(a => Math.abs(a.time / 100 - at) <= .035);
      if (hit) {
        if (++run >= 3) first = hit.time / 100;
      } else {
        if (first !== null) break;
        run = 0;
      }
    }
    if (first !== null) changes.push({ at: Math.round(first * 1000) / 1000, bpm });
  }
  return initial && changes.length ? { ...initial, changes } : null;
}

export function clickBuffer(context: AudioContext, duration: number, rhythm: Rhythm) {
  const rate = 8000;
  const buffer = context.createBuffer(1, Math.ceil(duration * rate), rate);
  const samples = buffer.getChannelData(0);
  for (const { time, accent } of beatTimes(rhythm, duration)) {
    const start = Math.round(time * rate);
    for (let i = 0; i < 360 && start + i < samples.length; i++) {
      samples[start + i] = (accent ? 0.2 : 0.13) * Math.exp(-i / 60) *
        Math.sin(2 * Math.PI * (accent ? 1320 : 880) * i / rate);
    }
  }
  return buffer;
}
