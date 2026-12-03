export const stems = ["vocals", "instrumental", "bass", "drums", "guitar", "piano", "other"] as const;
export type Stem = (typeof stems)[number];
export type Track = { gain: number; mute: boolean; solo: boolean };
export type Mix = { tracks: Partial<Record<Stem, Track>>; start: number; end: number };
export type Buffers = Partial<Record<Stem, AudioBuffer>> & { vocals: AudioBuffer };

export function volume(mix: Mix, stem: Stem) {
  const track = mix.tracks[stem]!;
  const hasSolo = stems.some((name) => mix.tracks[name]?.solo);
  return track.mute || (hasSolo && !track.solo) ? 0 : track.gain;
}

export class Player {
  private nodes: { source: AudioBufferSourceNode; gain: GainNode; stem: Stem }[] = [];
  private origin = 0;
  private offset = 0;
  private loop: [number, number] | null = null;
  playing = false;

  constructor(private context: AudioContext, readonly buffers: Buffers) {}

  get duration() { return this.buffers.vocals.duration; }

  get time() {
    if (!this.playing) return this.offset;
    const time = this.offset + Math.max(0, this.context.currentTime - this.origin);
    if (this.loop && time >= this.loop[1]) {
      const [start, end] = this.loop;
      return start + (time - start) % (end - start);
    }
    return Math.min(time, this.duration);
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
    this.origin = this.context.currentTime + 0.035;
    this.nodes = stems.filter((stem) => this.buffers[stem]).map((stem) => {
      const source = this.context.createBufferSource();
      const gain = this.context.createGain();
      source.buffer = this.buffers[stem]!;
      gain.gain.value = volume(mix, stem);
      if (this.loop) {
        source.loop = true;
        [source.loopStart, source.loopEnd] = this.loop;
      }
      source.connect(gain).connect(this.context.destination);
      source.start(this.origin, this.offset);
      return { source, gain, stem };
    });
    this.playing = true;
  }

  pause(position = this.time) {
    this.nodes.forEach(({ source, gain }) => {
      source.stop();
      source.disconnect();
      gain.disconnect();
    });
    this.nodes = [];
    this.playing = false;
    this.offset = position;
  }
}

export async function exportWav(buffers: Buffers, mix: Mix, loopOnly: boolean) {
  const { sampleRate, length } = buffers.vocals;
  const offset = loopOnly ? Math.round(mix.start * sampleRate) : 0;
  const last = loopOnly ? Math.min(length, Math.round(mix.end * sampleRate)) : length;
  const frames = last - offset;
  if (frames <= 0) throw new Error("Wybierz prawidłowy fragment.");
  const context = new OfflineAudioContext(2, frames, sampleRate);
  for (const stem of stems.filter((name) => buffers[name])) {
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
  let peak = 1;
  for (let frame = 0; frame < frames; frame++) {
    peak = Math.max(peak, Math.abs(left[frame]), Math.abs(right[frame]));
  }
  const scale = 32767 / peak;
  for (let frame = 0; frame < frames; frame++) {
    encoded.setInt16(44 + frame * 4, Math.round(left[frame] * scale), true);
    encoded.setInt16(46 + frame * 4, Math.round(right[frame] * scale), true);
  }
  return new Blob([encoded.buffer], { type: "audio/wav" });
}
