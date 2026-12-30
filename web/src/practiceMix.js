// The MP3 worker and the standalone player use this same mixer. Keep this
// module free of imports so that downloaded lessons work from a file URL.
export const sampleRate = 32000;
export function cycle(bars, beats, end, first, last) {
  const from = bars[first].start;
  const to = bars[last + 1]?.start ?? end;
  const period = 60 / bars[first].bpm;
  const lead = Math.round(beats * period * sampleRate);
  return { from, to, period, beats, lead, frames: lead + Math.round((to - from) * sampleRate) };
}

// Render only the requested window. All offsets are absolute sample indices
// within one pass, so a held note can span many chunks without a new attack.
export function mix(out, offset, part, span, voices, samples) {
  const { from, to, period, beats, lead, frames } = span;
  const sr = sampleRate;
  for (let b = 0; b < beats; b++) {
    const start = Math.round(sr * b * period) - offset;
    const stop = Math.min(out.length, start + Math.round(0.055 * sr));
    for (let i = Math.max(0, start); i < stop; i++) {
      const t = (i - start) / sr;
      out[i] = 0.14 * Math.exp(-145 * t) * Math.sin(2 * Math.PI * (b ? 880 : 1280) * t);
    }
  }
  for (const n of voices) {
    if ((part && part !== n.hand) || n.time >= to - 1e-7 || n.end <= from + 1e-7) continue;
    const start = lead + Math.round((Math.max(from, n.time) - from) * sr) - offset;
    const release = lead + Math.round((n.release - from) * sr) - offset;
    if (start >= out.length || release + sr / 4 <= 0) continue;
    const sample = samples[n.file];
    const stop = Math.min(out.length, release + sr / 4, start + Math.floor((sample.length - 1) / n.speed));
    for (let i = Math.max(0, start); i < stop; i++) {
      const index = (i - start) * n.speed;
      const a = Math.floor(index);
      const volume = i <= release ? n.level : n.level * Math.exp((release - i) / (sr * 0.047));
      out[i] += volume * (sample[a] + (sample[a + 1] - sample[a]) * (index - a));
    }
  }
  for (let i = 0; i < out.length; i++) {
    const gain = Math.min(1, (frames - offset - i) / (sr * 0.012));
    out[i] = Math.max(-1, Math.min(1, out[i] * gain));
  }
}
