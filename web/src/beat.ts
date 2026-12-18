export type Rhythm = {
  bpm: number;
  beats: number;
  anchor: number;
  grid: boolean;
  snap: boolean;
  click: boolean;
};

export const defaultRhythm: Rhythm = { bpm: 120, beats: 4, anchor: 0, grid: false, click: false, snap: false };

export function snapBar(time: number, rhythm: Rhythm, duration: number) {
  const bar = 60 * rhythm.beats / rhythm.bpm;
  const nearest = rhythm.anchor + Math.round((time - rhythm.anchor) / bar) * bar;
  const edge = time < duration / 2 ? 0 : duration;
  return Math.abs(time - edge) <= Math.abs(time - nearest) ? edge : nearest;
}

// Find periodic attacks rather than the pitch of a sustained note.
export function detectBeat(buffer: AudioBuffer) {
  const rate = buffer.sampleRate;
  const seconds = Math.min(90, buffer.duration);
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
  if (hits.length < 5) return null;

  // Locate the attack inside the 10 ms energy window, including attacks
  // split across two windows. Keep this fine timing for the final fit.
  const attacks = hits.map(hit => {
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
    const count = (hits[hits.length - 1] - hits[0]) / period + 1;
    for (let i = 0; i < period; i++) {
      const score = bins[i] / Math.sqrt(hits.length * count);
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
  return { bpm, anchor: step - phase < .1 ? 0 : Math.round(phase * 10) / 1000 };
}

export function clickBuffer(context: AudioContext, duration: number, rhythm: Rhythm) {
  const rate = 8000;
  const buffer = context.createBuffer(1, Math.ceil(duration * rate), rate);
  const samples = buffer.getChannelData(0);
  const step = 60 / rhythm.bpm;
  for (let beat = Math.ceil(-rhythm.anchor / step - 1e-8); ; beat++) {
    const start = Math.round((rhythm.anchor + beat * step) * rate);
    if (start >= samples.length) break;
    const accent = beat % rhythm.beats === 0;
    for (let i = 0; i < 360 && start + i < samples.length; i++) {
      samples[start + i] = (accent ? 0.2 : 0.13) * Math.exp(-i / 60) *
        Math.sin(2 * Math.PI * (accent ? 1320 : 880) * i / rate);
    }
  }
  return buffer;
}
