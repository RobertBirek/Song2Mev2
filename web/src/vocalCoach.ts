import type { Take } from "./takes";

export type CoachInput = {
  reference: Float32Array; voice: Float32Array; rate: number;
  start: number; tempo: number; semitones: number; shift: number;
};
export type Scores = { pitch: number; timing: number | null; coverage: number };
export type Passage = { start: number; end: number; tip: string };
export type Report = Scores & {
  target: number[]; sung: number[]; passages: Passage[]; entries: number;
};
export type Progress = Scores & {
  part?: "vocals" | "guitar";
  id: string; date: number; name: string; start: number; end: number; tempo: number; semitones: number;
};

// Only send the relevant mono segment to the worker. Never detach playback buffers.
export function coachInput(reference: AudioBuffer, take: Take): CoachInput {
  const stride = 7;
  const channels = Array.from({ length: reference.numberOfChannels }, (_, i) => reference.getChannelData(i));
  const from = Math.round(take.start * reference.sampleRate);
  const length = Math.min(reference.length - from, Math.round(take.samples.length * take.tempo));
  function downsample(data: Float32Array[], offset: number, size: number) {
    const result = new Float32Array(Math.max(0, Math.floor(size / stride)));
    for (const channel of data) {
      for (let i = 0, j = offset; i < result.length; i++, j += stride) {
        let sum = 0;
        for (let k = 0; k < stride; k++) sum += channel[j + k];
        result[i] += sum / (stride * data.length);
      }
    }
    return result;
  }
  return {
    reference: downsample(channels, from, length),
    voice: downsample([take.samples], 0, take.samples.length),
    rate: reference.sampleRate / stride, start: take.start, tempo: take.tempo,
    semitones: take.semitones, shift: take.shift / 1000,
  };
}

export const hop = 0.04;
export const tolerance = 0.5;

// YIN cumulative mean normalized difference. Return fractional MIDI notes,
// reserving zero for silence, noise and ambiguous pitch.
export function pitchDetector(rate: number, minHz = 45, maxHz = 1000) {
  const window = Math.round(rate * 0.03);
  const maxLag = Math.ceil(rate / minHz);
  const minLag = Math.floor(rate / maxHz);
  const diff = new Float64Array(maxLag + 2);
  return (samples: Float32Array, time: number) => {
    const first = Math.round(time * rate - (window + maxLag) / 2);
    if (first < 0 || first + window + maxLag + 1 > samples.length) return 0;
    let power = 0, sum = 0;
    for (let i = first; i < first + window; i++) {
      power += samples[i] ** 2;
      sum += samples[i];
    }
    if (power / window - (sum / window) ** 2 < 0.000009) return 0;
    let total = 0;
    for (let lag = 1; lag <= maxLag + 1; lag++) {
      let value = 0;
      for (let i = first; i < first + window; i++) {
        const delta = samples[i] - samples[i + lag];
        value += delta * delta;
      }
      total += value;
      diff[lag] = total ? value * lag / total : 1;
      const k = lag - 1;
      if (k < minLag || diff[k] >= 0.16 || diff[k] >= diff[k - 1] || diff[k] > diff[lag]) continue;
      const offset = (diff[k - 1] - diff[lag]) / (2 * (diff[k - 1] + diff[lag] - 2 * diff[k]));
      const hz = rate / (k + offset);
      return hz < minHz || hz > maxHz ? 0 : 69 + 12 * Math.log2(hz / 440);
    }
    return 0;
  };
}

function entrances(notes: number[]) {
  const starts: number[] = [];
  let gap = 3;
  notes.forEach((note, i) => {
    if (!note) { gap++; return; }
    if (gap >= 3 && notes[i + 1] && notes[i + 2]) starts.push(i);
    gap = 0;
  });
  return starts;
}

export function analyzeVoice(input: CoachInput): Report | null {
  const { rate, reference, voice, tempo, start, semitones, shift } = input;
  const pitch = pitchDetector(rate);
  const target: number[] = [], sung: number[] = [];
  const duration = Math.min(voice.length / rate, reference.length / rate / tempo);
  let shared = 0, voiced = 0, hits = 0;
  for (let i = 0; (i + 0.5) * hop < duration; i++) {
    const time = (i + 0.5) * hop;
    const note = pitch(reference, time * tempo);
    const goal = note ? note + semitones : 0;
    const mine = pitch(voice, time - shift);
    target.push(goal);
    sung.push(mine);
    if (!goal) continue;
    voiced++;
    if (!mine) continue;
    shared++;
    if (Math.abs(mine - goal) <= tolerance) hits++;
  }
  if (shared < 10) return null;

  // Only grade reference entries after an observable pause, but allow
  // the singer to anticipate the first entry within the timing tolerance.
  const expected = entrances(target).filter(i => i >= 3), actual = entrances(sung);
  const missed = new Set<number>();
  let cursor = 0;
  for (const onset of expected) {
    while (cursor < actual.length && actual[cursor] < onset - 3) cursor++;
    if (cursor < actual.length && actual[cursor] <= onset + 3) cursor++;
    else missed.add(onset);
  }

  // Rank short practice windows, with a lead-in and tail in source time.
  const difficult: (Passage & { weight: number })[] = [];
  const span = Math.round(2 / hop);
  for (let i = 0; i < target.length; i += span) {
    let high = 0, low = 0, absent = 0, late = 0;
    for (let j = i; j < Math.min(i + span, target.length); j++) {
      if (!target[j]) continue;
      if (missed.has(j)) late++;
      if (!sung[j]) absent++;
      else if (sung[j] - target[j] > tolerance) high++;
      else if (target[j] - sung[j] > tolerance) low++;
    }
    const weight = high + low + absent + late * 10;
    if (weight < 6) continue;
    const tip = late && high + low < 6 ? "Sprawdź moment wejścia"
      : absent > high + low ? "Brakuje części wokalu"
      : high > low ? "Za wysoko — obniż dźwięk" : "Za nisko — podnieś dźwięk";
    difficult.push({ weight, tip, start: start + Math.max(0, i * hop - 0.5) * tempo,
      end: start + Math.min(duration, (i + span) * hop + 0.5) * tempo });
  }
  return {
    target, sung, pitch: Math.round(100 * hits / shared), coverage: Math.round(100 * shared / voiced),
    timing: expected.length ? Math.round(100 * (expected.length - missed.size) / expected.length) : null,
    entries: expected.length, passages: difficult.sort((a, b) => b.weight - a.weight).slice(0, 5),
  };
}
