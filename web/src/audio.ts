export const stems = ["vocals", "instrumental", "bass", "drums", "guitar", "piano", "other"] as const;
export type Stem = (typeof stems)[number];
export type TrackId = Stem | `${"a" | "b" | "c"}_${Stem}`;
export type Track = { gain: number; mute: boolean; solo: boolean };
export type Mix = { tracks: Partial<Record<TrackId, Track>>; start: number; end: number };
export type Buffers = Partial<Record<TrackId, AudioBuffer>>;
type PitchCorrection = { node: StretchNode; latency: number };
export type VocalTiming = { position: (eventTime: number) => number | null; stop: () => void };

export function volume(mix: Mix, stem: TrackId) {
  const track = mix.tracks[stem]!;
  const hasSolo = Object.values(mix.tracks).some((item) => item?.solo);
  return track.mute || (hasSolo && !track.solo) ? 0 : track.gain;
}

export class Player {
  private nodes: { source: AudioBufferSourceNode; gain: GainNode; stem: TrackId }[] = [];
  private previewSource: AudioBufferSourceNode | null = null;
  private origin = 0;
  private offset = 0;
  private loop: [number, number] | null = null;
  private pitchCorrection: PitchCorrection | null = null;
  private pitchOutput: GainNode | null = null;
  tempo = 1;
  playing = false;

  constructor(private context: AudioContext, readonly buffers: Buffers) {}

  get duration() { return Object.values(this.buffers)[0]!.duration; }

  get time() {
    if (!this.playing) return this.offset;
    const time = this.offset + Math.max(0, this.context.currentTime - this.origin) * this.tempo;
    if (this.loop && time >= this.loop[1]) {
      const [start, end] = this.loop;
      return start + (time - start) % (end - start);
    }
    return Math.min(time, this.duration);
  }

  get playbackDelay() {
    return this.playing ? Math.max(0, this.origin - this.context.currentTime) : 0;
  }

  async prepareTempo(tempo: number): Promise<PitchCorrection | null> {
    if (tempo === 1) return null;
    if (!this.context.audioWorklet) throw new Error("Ta przeglądarka nie obsługuje zmiany tempa.");
    const { default: createStretch } = await import("signalsmith-stretch");
    const node = await createStretch(this.context);
    try {
      // The buffer sources slow down together; one stereo processor restores the pitch of their sum.
      await node.schedule({ active: true, semitones: -12 * Math.log2(tempo), tonalityHz: 8000 });
      return { node, latency: await node.latency() };
    } catch (problem) {
      node.port.close();
      throw problem;
    }
  }

  setTempo(tempo: number, correction: PitchCorrection | null, mix: Mix, looping: boolean) {
    const position = this.time;
    const wasPlaying = this.playing;
    this.dispose();
    this.tempo = tempo;
    this.pitchCorrection = correction;
    if (wasPlaying) this.play(position, mix, looping);
  }

  update(mix: Mix) {
    this.nodes.forEach(({ gain, stem }) => {
      gain.gain.setTargetAtTime(volume(mix, stem), this.context.currentTime, 0.008);
    });
  }

  play(position: number, mix: Mix, looping: boolean) {
    this.pause(position);
    this.loop = looping && mix.end - mix.start >= 0.05 ? [mix.start, mix.end] : null;
    if (this.loop && (position < this.loop[0] || position >= this.loop[1])) position = this.loop[0];
    this.offset = position >= this.duration ? 0 : position;
    const start = this.context.currentTime + 0.035;
    this.origin = start + (this.pitchCorrection?.latency ?? 0);
    const destination = this.pitchCorrection?.node ?? this.context.destination;
    if (this.pitchCorrection) {
      // Keep old processor tails inaudible while a seek or restart fills the new latency window.
      const output = this.context.createGain();
      output.gain.value = 0;
      output.gain.setValueAtTime(1, this.origin);
      this.pitchCorrection.node.connect(output).connect(this.context.destination);
      this.pitchOutput = output;
    }
    this.nodes = (Object.keys(this.buffers) as TrackId[]).map((stem) => {
      const source = this.context.createBufferSource();
      const gain = this.context.createGain();
      source.buffer = this.buffers[stem]!;
      source.playbackRate.value = this.tempo;
      gain.gain.value = volume(mix, stem);
      if (this.loop) {
        source.loop = true;
        [source.loopStart, source.loopEnd] = this.loop;
      }
      source.connect(gain).connect(destination);
      source.start(start, this.offset);
      return { source, gain, stem };
    });
    this.playing = true;
  }

  pause(position = this.time) {
    this.stopPreview();
    this.nodes.forEach(({ source, gain }) => {
      source.stop();
      source.disconnect();
      gain.disconnect();
    });
    this.nodes = [];
    if (this.pitchOutput) {
      this.pitchCorrection?.node.disconnect();
      this.pitchOutput.disconnect();
      this.pitchOutput = null;
    }
    this.playing = false;
    this.offset = position;
  }

  dispose() {
    this.pause();
    this.pitchCorrection?.node.port.close();
    this.pitchCorrection = null;
  }

  previewVocal(start: number, end: number) {
    const buffer = this.buffers.vocals ?? this.buffers.a_vocals;
    if (!buffer || !(0 <= start && start < end && end <= buffer.duration)) {
      throw new Error("Nie można odsłuchać tego zakresu wokalu.");
    }
    const from = Math.max(0, start - 0.35);
    const to = Math.min(buffer.duration, end + 0.35, from + 4);
    this.playVocal(buffer, from, to);
  }

  startVocalTiming(): VocalTiming {
    const buffer = this.buffers.vocals ?? this.buffers.a_vocals;
    if (!buffer) throw new Error("Brak ścieżki wokalu.");
    const { source, started } = this.playVocal(buffer, 0, buffer.duration);
    return {
      position: (eventTime) => {
        if (this.previewSource !== source) return null;
        const stamp = this.context.getOutputTimestamp?.();
        const heard = stamp?.contextTime !== undefined && stamp.performanceTime
          ? stamp.contextTime + (eventTime - stamp.performanceTime) / 1000
          : this.context.currentTime - (this.context.outputLatency || this.context.baseLatency || 0);
        return Math.max(0, Math.min(buffer.duration, this.context.currentTime - started, heard - started));
      },
      stop: () => { if (this.previewSource === source) this.stopPreview(); },
    };
  }

  private playVocal(buffer: AudioBuffer, from: number, to: number) {
    this.pause();
    const source = this.context.createBufferSource();
    source.buffer = buffer;
    source.connect(this.context.destination);
    source.onended = () => {
      source.disconnect();
      this.previewSource = null;
    };
    this.previewSource = source;
    const started = this.context.currentTime;
    source.start(started, from, to - from);
    return { source, started };
  }

  stopPreview() {
    const source = this.previewSource;
    if (!source) return;
    this.previewSource = null;
    source.onended = null;
    source.stop();
    source.disconnect();
  }
}

export async function exportWav(buffers: Buffers, mix: Mix, loopOnly: boolean, matchLevel = false) {
  const { sampleRate, length } = Object.values(buffers)[0]!;
  const offset = loopOnly ? Math.round(mix.start * sampleRate) : 0;
  const last = loopOnly ? Math.min(length, Math.round(mix.end * sampleRate)) : length;
  const frames = last - offset;
  if (frames <= 0) throw new Error("Wybierz prawidłowy fragment.");
  const context = new OfflineAudioContext(2, frames, sampleRate);
  for (const stem of Object.keys(buffers) as TrackId[]) {
    const source = context.createBufferSource();
    const gain = context.createGain();
    source.buffer = buffers[stem]!;
    gain.gain.value = volume(mix, stem);
    source.connect(gain).connect(context.destination);
    source.start(0, offset / sampleRate);
  }
  const rendered = await context.startRendering();
  const left = rendered.getChannelData(0);
  const right = rendered.getChannelData(1);
  const encoded = new DataView(new ArrayBuffer(44 + frames * 4));
  const word = (offset: number, text: string) => {
    [...text].forEach((char, index) => encoded.setUint8(offset + index, char.charCodeAt(0)));
  };
  word(0, "RIFF"); encoded.setUint32(4, 36 + frames * 4, true);
  word(8, "WAVE"); word(12, "fmt "); encoded.setUint32(16, 16, true);
  encoded.setUint16(20, 1, true); encoded.setUint16(22, 2, true);
  encoded.setUint32(24, sampleRate, true); encoded.setUint32(28, sampleRate * 4, true);
  encoded.setUint16(32, 4, true); encoded.setUint16(34, 16, true);
  word(36, "data"); encoded.setUint32(40, frames * 4, true);
  let peak = 0;
  let energy = 0;
  let measuredFrames = 0;
  const blockFrames = Math.round(sampleRate * 0.4);
  for (let start = 0; start < frames; start += blockFrames) {
    const end = Math.min(start + blockFrames, frames);
    let blockEnergy = 0;
    for (let frame = start; frame < end; frame++) {
      const l = left[frame], r = right[frame];
      peak = Math.max(peak, Math.abs(l), Math.abs(r));
      if (matchLevel) blockEnergy += (l * l + r * r) / 2;
    }
    if (blockEnergy > (end - start) * 1e-5) { // Ignore blocks quieter than −50 dBFS RMS.
      energy += blockEnergy;
      measuredFrames += end - start;
    }
  }
  const targetRms = 10 ** (-18 / 20);
  const ceiling = 10 ** (-1 / 20);
  const gain = matchLevel && peak > 0
    ? Math.min(measuredFrames ? targetRms / Math.sqrt(energy / measuredFrames) : 1, ceiling / peak, 10 ** (18 / 20))
    : 1 / Math.max(1, peak);
  const scale = 32767 * gain;
  for (let frame = 0; frame < frames; frame++) {
    encoded.setInt16(44 + frame * 4, Math.round(left[frame] * scale), true);
    encoded.setInt16(46 + frame * 4, Math.round(right[frame] * scale), true);
  }
  return new Blob([encoded.buffer], { type: "audio/wav" });
}
import type { StretchNode } from "signalsmith-stretch";
