import { calibrationTone, estimateLatency } from "./latency";
import { Player, exportWav, volume, type Buffers, type Mix, type TrackId } from "./audio";

export type Settings = {
  start: number; end: number; tempo: number; semitones: number; part: "vocals" | "guitar";
};
export type Take = Settings & {
  name: string; samples: Float32Array; latency: number; calibrated?: boolean; shift: number; gain: number;
};

type CaptureSettings = Omit<Settings, "part"> & { part: Settings["part"] | "bass" };
const modules = new WeakMap<AudioContext, Promise<void>>();

export function backing(mix: Mix, part: CaptureSettings["part"] | Settings["part"][], original = false) {
  const parts = typeof part === "string" ? [part] : part;
  const tracks = { ...mix.tracks };
  const output = { ...mix, tracks };
  const all = Object.keys(tracks) as TrackId[];
  const ids = all.filter(id => parts.some(name => id === name || id.endsWith(`_${name}`)));
  const heard = ids.filter(id => volume(mix, id) > 0);
  // A replaced solo can hide A Other and the user's existing C levels.
  for (const id of ids) tracks[id] = { ...tracks[id]!, solo: false };
  // C is the six-way decomposition of A Other. Substitute its stems in
  // the recording mix only, so the guitar can actually be removed.
  const other = tracks.a_other;
  if (parts.includes("guitar") && other && tracks.c_guitar && volume(output, "a_other") > 0) {
    for (const id of all) {
      if (id.startsWith("c_") && !heard.includes(id) && volume(output, id) === 0) tracks[id] = { ...other };
    }
    tracks.a_other = { ...other, mute: true, solo: false };
  }
  // Prefer the versions heard in the mixer over any added by substitution.
  const audible = heard.length ? heard : ids.filter(id => !tracks[id]!.mute && tracks[id]!.gain > 0);
  const soloBacking = all.some(id => !ids.includes(id) && tracks[id]!.solo);
  for (const id of ids) {
    const track = tracks[id]!;
    const restore = original && (audible.length ? audible.includes(id) : id === ids[0]);
    tracks[id] = { ...track, mute: !restore, gain: track.gain || 1, solo: restore && soloBacking };
  }
  return output;
}

async function prepare(context: AudioContext, buffers: Buffers, mix: Mix, settings: CaptureSettings, signal: AbortSignal) {
  await context.resume();
  signal.throwIfAborted();
  const player = new Player(context, buffers);
  const correction = await player.prepareTempo(settings.tempo, settings.semitones);
  player.semitones = settings.semitones;
  player.setTempo(settings.tempo, correction, mix, false);
  if (signal.aborted) player.dispose();
  signal.throwIfAborted();
  signal.addEventListener("abort", () => player.dispose(), { once: true });
  return player;
}

export async function loopPassage(context: AudioContext, buffers: Buffers, mix: Mix,
  settings: CaptureSettings, signal: AbortSignal) {
  const player = await prepare(context, buffers, mix, settings, signal);
  signal.throwIfAborted();
  const passage = { ...mix, start: settings.start, end: settings.end };
  player.play(settings.start, backing(passage, settings.part), true);
}

type Capture = {
  signal: AbortSignal;
  started: (stop: () => void) => void;
  progress: (seconds: number, peak: number) => void;
};

type Calibration = { device: string; seconds: number };
let calibrations = new WeakMap<AudioContext, Calibration>();
let audioRoute = new AbortController();
// A route change can invalidate the round trip even for the same microphone.
// Keep no device identifiers or calibration audio in persistent storage.
navigator.mediaDevices?.addEventListener?.("devicechange", () => {
  calibrations = new WeakMap();
  audioRoute.abort(new Error("Zmieniono urządzenie audio. Powtórz pomiar opóźnienia."));
  audioRoute = new AbortController();
});

export function calibration(context: AudioContext) {
  return calibrations.get(context)?.seconds;
}

export function forgetCalibration(context: AudioContext) {
  calibrations.delete(context);
}

export async function calibrate(context: AudioContext, cancel: AbortSignal) {
  const signal = AbortSignal.any([cancel, audioRoute.signal]);
  const { buffer, tone } = calibrationTone(context);
  const source = context.createBufferSource();
  source.buffer = buffer;
  source.connect(context.destination);
  let device = "";
  try {
    const { samples } = await recordInput(context, { signal, started: () => {}, progress: () => {} }, info => {
      device = info.deviceId ?? "";
      const origin = context.currentTime + .05;
      source.start(origin);
      return { origin, seconds: buffer.duration, latency: 0 };
    });
    signal.throwIfAborted();
    const seconds = estimateLatency(samples, tone, context.sampleRate);
    calibrations.set(context, { device, seconds });
    return seconds;
  } finally {
    source.disconnect();
  }
}

export async function capture(context: AudioContext, buffers: Buffers, mix: Mix, settings: CaptureSettings,
  options: Capture) {
  const player = await prepare(context, buffers, mix, settings, options.signal);
  try {
    return await recordInput(context, options, info => {
      const current = calibrations.get(context);
      if (current && current.device !== (info.deviceId ?? "")) forgetCalibration(context);
      const measured = calibration(context);
      const latency = measured ?? Math.min(1, (context.baseLatency || 0) +
        (context.outputLatency || 0) + (info.latency || 0));
      const seconds = (settings.end - settings.start) / settings.tempo;
      const origin = player.play(settings.start, backing(mix, settings.part), false, null, seconds);
      return { origin, seconds, latency, calibrated: measured !== undefined };
    });
  } finally {
    player.dispose();
  }
}

type Timing = { origin: number; seconds: number; latency: number; calibrated?: boolean };
async function recordInput(context: AudioContext, { signal, started, progress }: Capture,
  schedule: (info: MediaTrackSettings & { latency?: number }) => Timing) {
  if (!navigator.mediaDevices?.getUserMedia || !context.audioWorklet)
    throw new Error("Nagrywanie wymaga obsługi mikrofonu i AudioWorklet przez przeglądarkę.");
  await context.resume();
  signal.throwIfAborted();
  if (!modules.has(context)) {
    modules.set(context, context.audioWorklet.addModule(new URL("./microphone.js", import.meta.url)).catch(error => {
      modules.delete(context);
      throw error;
    }));
  }
  await modules.get(context);
  signal.throwIfAborted();
  const stream = await navigator.mediaDevices.getUserMedia({ audio: {
    channelCount: 1, echoCancellation: false, autoGainControl: false, noiseSuppression: false,
  } });
  const release = () => stream.getTracks().forEach(track => track.stop());
  let node: AudioWorkletNode | undefined;
  let source: MediaStreamAudioSourceNode | undefined;
  try {
    signal.throwIfAborted();
    const track = stream.getAudioTracks()[0];
    const rate = context.sampleRate;
    source = context.createMediaStreamSource(stream);
    node = new AudioWorkletNode(context, "song2me-microphone", {
      channelCount: 1, channelCountMode: "explicit", outputChannelCount: [1],
    });
    source.connect(node).connect(context.destination);
    const { origin, seconds, latency, calibrated } = schedule(track.getSettings());
    const samples = new Float32Array(Math.round(seconds * rate));
    const first = Math.round((origin + latency) * rate);
    const processor = node;
    return await new Promise<Pick<Take, "samples" | "latency" | "calibrated">>((resolve, reject) => {
      signal.addEventListener("abort", () => reject(signal.reason), { once: true });
      track.onended = () => reject(new Error("Mikrofon został odłączony."));
      processor.onprocessorerror = () => reject(new Error("Błąd przetwarzania sygnału mikrofonu."));
      processor.port.onmessage = ({ data }) => {
        const offset = data.frame - first;
        if (data.done) {
          if (offset < 0.05 * rate) reject(new Error("Nagranie jest za krótkie. Spróbuj ponownie."));
          else resolve({ latency, calibrated, samples: offset >= samples.length ? samples : samples.slice(0, offset) });
          return;
        }
        const block: Float32Array = data.samples;
        if (offset >= samples.length || offset + block.length <= 0) return;
        const valid = block.subarray(Math.max(0, -offset), samples.length - offset);
        samples.set(valid, Math.max(offset, 0));
        let peak = 0;
        for (const sample of valid) peak = Math.max(peak, Math.abs(sample));
        progress(Math.min(seconds, (offset + block.length) / rate), peak);
      };
      processor.port.postMessage({ end: first + samples.length });
      started(() => processor.port.postMessage("stop"));
    });
  } finally {
    release();
    source?.disconnect();
    node?.port.postMessage("stop");
    node?.disconnect();
    node?.port.close();
  }
}

function aligned(context: AudioContext, take: Take) {
  const buffer = context.createBuffer(1, take.samples.length, context.sampleRate);
  const shift = Math.round(take.shift * context.sampleRate / 1000);
  if (Math.abs(shift) < take.samples.length)
    buffer.getChannelData(0).set(take.samples.subarray(Math.max(0, -shift), take.samples.length - Math.max(0, shift)), Math.max(0, shift));
  return buffer;
}

export function takeWav(context: AudioContext, take: Take) {
  const buffer = aligned(context, take);
  return exportWav({ other: buffer }, {
    start: 0, end: buffer.duration, tracks: { other: { gain: take.gain, solo: false, mute: false } },
  }, false);
}

export async function compareTake(context: AudioContext, buffers: Buffers, mix: Mix, take: Take,
  signal: AbortSignal, done: () => void) {
  const player = await prepare(context, buffers, mix, take, signal);
  signal.throwIfAborted();
  const voice = context.createBufferSource();
  voice.buffer = aligned(context, take);
  const level = context.createGain();
  level.gain.value = take.gain * (mix.master ?? 1);
  voice.connect(level).connect(context.destination);
  voice.onended = done;
  signal.addEventListener("abort", () => {
    voice.onended = null;
    voice.stop();
    voice.disconnect();
    level.disconnect();
  }, { once: true });
  const origin = player.play(take.start, backing(mix, take.part), false, null, voice.buffer.duration);
  voice.start(origin);
  return (original: boolean, gain: number) => {
    player.update(backing(mix, take.part, original));
    // The dry microphone bypasses the backing's pitch/tempo processor.
    const at = Math.max(origin, context.currentTime + player.processingLatency);
    level.gain.setTargetAtTime(original ? 0 : gain * (mix.master ?? 1), at, 0.008);
  };
}
