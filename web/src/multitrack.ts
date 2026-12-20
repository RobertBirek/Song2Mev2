import type { StretchNode } from "signalsmith-stretch";
import { ceiling, StereoLimiter } from "./mixEffects";
import { connectTrack, volume, type Buffers, type Mix, type TrackId } from "./audio";
import { backing, type Settings } from "./takes";
import { readTake, type TakeKey } from "./takeStorage";

type Span = Pick<Settings, "start" | "end">;
export type Lane = Span & {
  key: TakeKey; part: Settings["part"]; trim?: Span;
  gain: number; pan: number; mute: boolean; tone: number; reverb: number; compress: boolean;
};
type Timeline = Omit<Settings, "part">;
export type Session = { lanes: Lane[]; includeBacking: boolean; matchLevel?: boolean; timeline?: Timeline };
export const storageKey = (project: string) => `song2me-studio:${project}`;
export const emptySession: Session = { lanes: [], includeBacking: true };

// Keep damaged cuts intact across saves. Only a missing cut means "full take".
export function laneClip(lane: Lane, trim = lane.trim): Span | null {
  if (trim === undefined) return lane;
  return Number.isFinite(trim?.start) && Number.isFinite(trim?.end)
    && lane.start <= trim.start && trim.start < trim.end && trim.end <= lane.end ? trim : null;
}

export function intersection(clip: Span | null, timeline: Span) {
  if (!clip) return null;
  const start = Math.max(clip.start, timeline.start), end = Math.min(clip.end, timeline.end);
  return start < end ? { start, end } : null;
}

// Compare the exact bytes that were opened, including legacy fields. A blocked
// read is different from a missing key and must never authorize a write.
export function readStudio(project: string) {
  try { return localStorage.getItem(storageKey(project)); }
  catch { return undefined; }
}

export function restore(project: string, saved: TakeKey[], duration: number, version: string | null): Session {
  try {
    const data: Session = JSON.parse(version ?? "null");
    if (!Array.isArray(data?.lanes)) return emptySession;
    const lanes = data.lanes.filter(lane => Array.isArray(lane?.key) && saved.some(k => k[1] === lane.key[1] && k[2] === lane.key[2])
      && lane.key[0] === project && [lane.gain, lane.pan, lane.tone, lane.reverb, lane.start, lane.end].every(Number.isFinite)
      && lane.start >= 0 && lane.end > lane.start
      && lane.gain >= 0 && lane.gain <= 2 && Math.abs(lane.pan) <= 1 && Math.abs(lane.tone) <= 12
      && lane.reverb >= 0 && lane.reverb <= 1).slice(0, 4);
    if (!lanes.length) return emptySession;
    const t = data.timeline;
    const timeline = t && [1, 0.9, 0.75, 0.6].includes(t.tempo) && Number.isInteger(t.semitones)
      && Math.abs(t.semitones) <= 6 && Number.isFinite(t.start) && Number.isFinite(t.end)
      && t.start >= 0 && t.end <= duration && t.end - t.start >= 0.05 ? t : undefined;
    return { lanes, includeBacking: !!data.includeBacking, matchLevel: data.matchLevel === true, timeline };
  } catch { return emptySession; }
}

// Measure only the retained dry audio. Use the same RMS target, silence gate
// and gain limits as WAV export, independently for each microphone take.
function matchedGain(samples: Float32Array, rate: number) {
  const block = Math.round(rate * 0.4);
  let energy = 0, frames = 0, peak = 0;
  for (let start = 0; start < samples.length; start += block) {
    const end = Math.min(start + block, samples.length);
    let sum = 0;
    for (let i = start; i < end; i++) {
      const sample = samples[i];
      peak = Math.max(peak, Math.abs(sample));
      sum += sample * sample;
    }
    if (sum > (end - start) * 1e-5) {
      energy += sum;
      frames += end - start;
    }
  }
  if (!peak) return 1;
  const gain = frames ? 10 ** (-18 / 20) / Math.sqrt(energy / frames) : 1;
  return Math.min(gain, ceiling / peak, 10 ** (18 / 20));
}

// All paths meet at this offset, including processors that need lookahead.
const lead = 1;
export function renderedMix(duration: number): Mix {
  return { start: lead, end: lead + duration, tracks: { other: { gain: 1, mute: false, solo: false } } };
}

function room(context: OfflineAudioContext) {
  const impulse = context.createBuffer(2, context.sampleRate * 1.2, context.sampleRate);
  let seed = 1234;
  for (let channel = 0; channel < 2; channel++) {
    const data = impulse.getChannelData(channel);
    for (let i = 0; i < data.length; i++) {
      seed = Math.imul(1664525, seed) + 1013904223 | 0;
      data[i] = seed / 2147483648 * (1 - i / data.length) ** 3;
    }
  }
  const reverb = context.createConvolver();
  reverb.buffer = impulse;
  reverb.connect(context.destination);
  return reverb;
}

export async function renderSession(buffers: Buffers, mix: Mix, settings: Settings, session: Session,
  signal: AbortSignal, overdub = false) {
  const { start, end, tempo, semitones } = settings;
  const rate = Object.values(buffers)[0]!.sampleRate;
  const duration = (end - start) / tempo;
  const context = new OfflineAudioContext(2, Math.round((lead + duration) * rate), rate);
  const processors: StretchNode[] = [];
  let reverb: ConvolverNode | undefined;
  async function correct(destination: AudioNode, speed: number, transpose: number) {
    const pitch = transpose - 12 * Math.log2(speed);
    if (Math.abs(pitch) < 1e-6) return { input: destination, delay: 0 };
    const { default: createStretch } = await import("signalsmith-stretch");
    const input = await createStretch(context);
    processors.push(input);
    await input.schedule({ active: true, semitones: pitch, tonalityHz: 8000 });
    const delay = await input.latency();
    if (delay > lead - 0.01) throw new Error("Zbyt duże opóźnienie korekcji tempa.");
    input.connect(destination);
    return { input, delay };
  }
  try {
    // A cut may fall entirely in the padding created by the take's shift.
    // Substitute only parts for which we actually scheduled microphone samples.
    const parts: Lane["part"][] = [];
    for (const lane of session.lanes) {
      if (lane.mute || lane.gain <= 0) continue;
      const clip = intersection(laneClip(lane), settings);
      if (!clip) continue;
      signal.throwIfAborted();
      const take = await readTake(lane.key);
      signal.throwIfAborted();
      if (!take) throw new Error("Brak nagrania na tym urządzeniu. Otwórz panel ponownie.");
      const speed = tempo / take.tempo;
      // Map the intersection to microphone samples. The saved shift is in
      // wall-clock milliseconds of the take, not seconds of the original song.
      const shift = Math.round(take.shift * rate / 1000);
      const first = Math.max(0, shift, Math.round((clip.start - take.start) * rate / take.tempo));
      const last = Math.min(take.samples.length, take.samples.length + shift,
        Math.round((clip.end - take.start) * rate / take.tempo));
      if (last <= first) continue;
      const samples = take.samples.subarray(first - shift, last - shift);
      const gain = session.matchLevel ? matchedGain(samples, rate) : lane.gain;
      const buffer = context.createBuffer(1, samples.length, rate);
      buffer.getChannelData(0).set(samples);
      const source = context.createBufferSource();
      source.buffer = buffer;
      source.playbackRate.value = speed;
      const eq = context.createBiquadFilter();
      eq.channelCountMode = "explicit";
      eq.channelCount = 1;
      eq.type = "highshelf";
      eq.frequency.value = 1800;
      eq.gain.value = lane.tone;
      const { input, delay } = await correct(eq, speed, semitones - take.semitones);
      source.connect(input);
      const level = context.createGain();
      const position = (take.start - start + first * take.tempo / rate) / tempo;
      // The stretch processor can smear an attack into the preroll.
      // Gate the dry track before the reverb send so its tail can still ring.
      level.gain.value = 0;
      level.gain.setValueAtTime(gain * (mix.master ?? 1), lead + position);
      level.gain.setValueAtTime(0, lead + position + buffer.duration / speed);
      if (lane.compress) {
        const compressor = context.createDynamicsCompressor();
        compressor.threshold.value = -22;
        compressor.ratio.value = 3;
        eq.connect(compressor).connect(level);
      } else eq.connect(level);
      const pan = context.createStereoPanner();
      pan.pan.value = lane.pan;
      level.connect(pan).connect(context.destination);
      if (lane.reverb) {
        const send = context.createGain();
        send.gain.value = lane.reverb;
        pan.connect(send).connect(reverb ??= room(context));
      }
      source.start(lead + position - delay - (lane.compress ? 0.006 : 0));
      parts.push(lane.part);
    }
    signal.throwIfAborted();
    if (!parts.length) throw new Error("W tym zakresie nie ma aktywnych nagrań. Sprawdź cięcie i przesunięcie partii.");
    if (session.includeBacking) {
      if (overdub) parts.push(settings.part);
      const base = backing(mix, parts);
      const { input, delay } = await correct(context.destination, tempo, semitones);
      for (const id of Object.keys(buffers) as TrackId[]) {
        if (!volume(base, id)) continue;
        const source = context.createBufferSource();
        source.buffer = buffers[id]!;
        source.playbackRate.value = tempo;
        connectTrack(context, source, input, base, id);
        source.start(lead - delay, start, end - start);
      }
    }
    signal.throwIfAborted();
    const rendered = await context.startRendering();
    signal.throwIfAborted();
    if (mix.limiter) {
      new StereoLimiter(rate).process(rendered.getChannelData(0), rendered.getChannelData(1), rendered.length);
    }
    return { buffers: { other: rendered }, mix: renderedMix(duration) };
  } finally {
    for (const node of processors) { node.disconnect(); node.port.close(); }
  }
}
