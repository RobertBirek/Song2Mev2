import { PracticeTimeline } from "./practice";
import { ceiling, equalizer, StereoLimiter, trackEq } from "./mixEffects";
import limiterUrl from "./limiter.worklet.ts?worker&url";
import { clickBuffer, type Rhythm } from "./beat";
import type { PracticePlayback, PracticeSettings } from "./practice";
import type { Bounds, RiffInstrument, RiffNote } from "./riffs";
import type { StretchNode } from "signalsmith-stretch";

export const stems = ["vocals", "instrumental", "bass", "drums", "guitar", "piano", "other"] as const;
export type Stem = (typeof stems)[number];
export type TrackId = Stem | `${"a" | "b" | "c"}_${Stem}`;
export type Track = { gain: number; mute: boolean; solo: boolean; pan?: number; eq?: number[] };
export type Mix = { tracks: Partial<Record<TrackId, Track>>; start: number; end: number; rhythm?: Rhythm; master?: number; limiter?: boolean };
export type Buffers = Partial<Record<TrackId, AudioBuffer>>;
type PitchCorrection = { node: StretchNode; latency: number };
export type VocalTiming = { position: (eventTime: number) => number | null; stop: () => void };
export type RiffGuide = Bounds & { notes: readonly RiffNote[] };
type GuideAudio = Bounds & { buffer: AudioBuffer };
type RiffExercise = { instrument: RiffInstrument; guide: GuideAudio };

function addRiffTone(samples: Float32Array, from: number, to: number, rate: number, pitch: number) {
  const frequency = 440 * 2 ** ((pitch - 69) / 12);
  const harmonic = 2 * frequency < rate / 2 ? 0.22 : 0;
  for (let i = from; i < to; i++) {
    const time = (i - from) / rate;
    const phase = 2 * Math.PI * frequency * time;
    const envelope = Math.min(1, time / 0.015, (to - i) / rate / 0.08);
    samples[i] += 0.22 * envelope * (Math.sin(phase) + harmonic * Math.sin(2 * phase));
  }
}

export function volume(mix: Mix, stem: TrackId) {
  const track = mix.tracks[stem]!;
  const hasSolo = Object.values(mix.tracks).some((item) => item?.solo);
  return track.mute || (hasSolo && !track.solo) ? 0 : track.gain * (mix.master ?? 1);
}

export function connectTrack(context: BaseAudioContext, source: AudioBufferSourceNode, destination: AudioNode, mix: Mix, stem: TrackId) {
  const gain = context.createGain();
  gain.gain.value = volume(mix, stem);
  const pan = context.createStereoPanner();
  pan.channelCountMode = "explicit";
  pan.pan.value = mix.tracks[stem]!.pan ?? 0;
  source.connect(gain);
  const eq = trackEq(context, gain, pan, mix.tracks[stem]!.eq);
  pan.connect(destination);
  return { source, gain, pan, stem, eq };
}

const limiterModules = new WeakMap<AudioContext, Promise<void>>();

export class Player {
  private nodes: ReturnType<typeof connectTrack>[] = [];
  private output: GainNode | null = null;
  private monitor: GainNode | null = null;
  private limiter: AudioWorkletNode | null = null;
  private analysers: AnalyserNode[] = [];
  private readonly meterData = new Float32Array(4096);
  private previewSource: AudioBufferSourceNode | null = null;
  private riffGuide: GuideAudio | null = null;
  private riffVoices = new Set<AudioBufferSourceNode>();
  private riffRehearsal: { instrument: RiffInstrument; listenUntil: number; endAt: number; lapDuration: number } | null = null;
  private origin = 0;
  private offset = 0;
  private loop: [number, number] | null = null;
  private pitchCorrection: PitchCorrection | null = null;
  private pitchOutput: GainNode | null = null;
  private manualTempo = 1;
  semitones = 0;
  private practice: {
    riff?: RiffExercise;
    settings: PracticeSettings;
    correction: PitchCorrection;
    completed: number;
    partial: boolean;
    timeline: PracticeTimeline | null;
  } | null = null;
  private countIn: OscillatorNode[] = [];
  private countBeat = 0;
  private clicks: AudioBuffer | null = null;
  private clickSource: AudioBufferSourceNode | null = null;
  playing = false;

  constructor(private context: AudioContext, public buffers: Buffers) {}

  async prepareLimiter() {
    if (!this.context.audioWorklet) throw new Error("Ta przeglądarka nie obsługuje limitera.");
    let task = limiterModules.get(this.context);
    if (!task) {
      task = this.context.audioWorklet.addModule(limiterUrl);
      limiterModules.set(this.context, task);
    }
    try { await task; }
    catch {
      limiterModules.delete(this.context);
      throw new Error("Nie udało się wczytać limitera. Spróbuj ponownie.");
    }
  }

  private disconnectLimiter() {
    if (!this.limiter) return;
    this.limiter.port.postMessage("stop");
    this.limiter.disconnect();
    this.limiter.port.close();
    this.limiter = null;
  }

  private routeLimiter(enabled: boolean) {
    if (!this.output || !this.monitor || enabled === !!this.limiter) return;
    const node = enabled ? new AudioWorkletNode(this.context, "song2me-limiter", {
      outputChannelCount: [2], channelCountMode: "explicit", channelCount: 2,
    }) : null;
    this.output.disconnect();
    this.disconnectLimiter();
    this.limiter = node;
    if (node) this.output.connect(node).connect(this.monitor);
    else this.output.connect(this.monitor);
  }

  get duration() { return Object.values(this.buffers)[0]!.duration; }

  get time() {
    return this.playing ? this.positionAt(this.context.currentTime) : this.offset;
  }

  private positionAt(at: number) {
    if (this.practice?.timeline) return this.practice.timeline.progress(at).position;
    const time = this.offset + Math.max(0, at - this.origin) * this.tempo;
    if (this.loop && time >= this.loop[1]) {
      const [start, end] = this.loop;
      return start + (time - start) % (end - start);
    }
    return Math.min(time, this.duration);
  }

  get tempo() {
    return this.practice?.timeline?.progress(this.context.currentTime).tempo ?? (this.practice
      ? Math.min(this.practice.settings.targetPercent, this.practice.settings.startPercent +
        Math.floor(this.practice.completed / this.practice.settings.repetitions) * this.practice.settings.stepPercent) / 100
      : this.manualTempo);
  }

  get exerciseTempo() { return this.manualTempo; }

  get rehearsalInstrument() {
    // Pausing releases the scheduled sources, but the ladder can still resume.
    return this.practice?.riff?.instrument ?? this.riffRehearsal?.instrument;
  }

  get riffRehearsalPhase() {
    if (this.practice?.riff) {
      const progress = this.practiceProgress!;
      if (this.riffRehearsal && this.context.currentTime >= this.riffRehearsal.endAt) return 4;
      return progress.completed % this.practice.settings.repetitions;
    }
    const rehearsal = this.riffRehearsal;
    if (!rehearsal) return null;
    const now = this.context.currentTime;
    if (now >= rehearsal.endAt) return 4;
    return now < rehearsal.listenUntil ? 0 : 1 + Math.floor((now - rehearsal.listenUntil) / rehearsal.lapDuration);
  }

  riffExercise(mix: Mix, instrument: RiffInstrument): RiffExercise | undefined {
    if (mix.end - mix.start < 0.05 || this.riffGuide?.start !== mix.start || this.riffGuide.end !== mix.end) return;
    return { instrument, guide: this.riffGuide };
  }

  startRiffRehearsal(mix: Mix, instrument: RiffInstrument) {
    if (!this.riffExercise(mix, instrument)) return;
    this.stopPractice();
    this.play(mix.start, mix, true, null, undefined, instrument);
  }

  private rehearsalTrack(stem: TrackId) {
    const instrument = this.riffRehearsal?.instrument;
    return instrument !== undefined && (stem === instrument || stem.slice(2) === instrument);
  }

  get practiceProgress() {
    if (!this.practice) return null;
    return {
      completed: this.practice.timeline?.progress(this.context.currentTime).completed ?? this.practice.completed,
      tempo: this.tempo,
      countingIn: this.countIn.length > 0 && this.playbackDelay > 0.05,
    };
  }

  get practicePlayback(): PracticePlayback | undefined {
    if (!this.playing || !this.loop || !this.practice?.timeline) return;
    return {
      clock: Date.now() - this.context.currentTime * 1000,
      start: this.loop[0],
      end: this.loop[1],
      legs: this.practice.timeline.legs,
    };
  }

  get playbackDelay() {
    return this.playing ? Math.max(0, this.origin - this.context.currentTime) : 0;
  }

  get remainingBeats() {
    return this.countBeat ? Math.min(this.countIn.length, Math.ceil(this.playbackDelay / this.countBeat)) : 0;
  }

  get processingLatency() {
    return (this.practice?.correction ?? this.pitchCorrection)?.latency ?? 0;
  }

  async prepareTempo(tempo: number, semitones = this.semitones, force = false): Promise<PitchCorrection | null> {
    if (tempo === 1 && !semitones && !force) return null;
    if (!this.context.audioWorklet) throw new Error("Ta przeglądarka nie obsługuje zmiany tempa.");
    const { default: createStretch } = await import("signalsmith-stretch");
    const node = await createStretch(this.context);
    try {
      // The buffer sources slow down together; one stereo processor restores the pitch of their sum.
      await node.schedule({ active: true, semitones: semitones - 12 * Math.log2(tempo), tonalityHz: 8000 });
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
    this.manualTempo = tempo;
    this.pitchCorrection = correction;
    if (wasPlaying) this.play(position, mix, looping);
  }

  update(mix: Mix) {
    this.routeLimiter(!!mix.limiter);
    this.nodes.forEach(({ gain, pan, stem, eq }) => {
      eq.update(mix.tracks[stem]!.eq);
      gain.gain.setTargetAtTime(this.rehearsalTrack(stem) ? 0 : volume(mix, stem), this.context.currentTime, 0.008);
      pan.pan.setTargetAtTime(mix.tracks[stem]!.pan ?? 0, this.context.currentTime, 0.008);
    });
  }

  peakDb(channel: number) {
    const analyser = this.analysers[channel];
    if (!analyser) return -60;
    analyser.getFloatTimeDomainData(this.meterData);
    let peak = 0.001;
    for (let i = 0; i < this.meterData.length; i++) peak = Math.max(peak, Math.abs(this.meterData[i]));
    return 20 * Math.log10(peak);
  }

  private connectOutput(mix: Mix) {
    const bus = this.context.createGain();
    const monitor = this.monitor = this.context.createGain();
    const splitter = this.context.createChannelSplitter(2);
    bus.connect(monitor);
    monitor.connect(this.context.destination);
    monitor.connect(splitter);
    this.analysers = [0, 1].map((channel) => {
      const analyser = this.context.createAnalyser();
      analyser.fftSize = this.meterData.length;
      splitter.connect(analyser, channel);
      return analyser;
    });
    this.output = bus;
    this.routeLimiter(!!mix.limiter);
    return bus;
  }

  async preparePractice(settings: PracticeSettings) {
    return (await this.prepareTempo(settings.startPercent / 100, this.semitones, true))!;
  }

  prepareTransposition(semitones: number) {
    return this.prepareTempo(this.manualTempo, semitones);
  }

  setTransposition(semitones: number, correction: PitchCorrection | null, mix: Mix, looping: boolean) {
    const position = this.time;
    const wasPlaying = this.playing;
    this.pause(position);
    this.pitchCorrection?.node.port.close();
    this.pitchCorrection = correction;
    this.semitones = semitones;
    if (wasPlaying) this.play(position, mix, looping);
  }

  startPractice(settings: PracticeSettings, correction: PitchCorrection, mix: Mix, riff?: RiffExercise) {
    this.stopPractice();
    this.practice = { settings, correction, riff, completed: 0, partial: false, timeline: null };
    this.play(mix.start, mix, true, settings.bpm);
  }

  stopPractice() {
    if (!this.practice) return;
    this.pause();
    this.practice.correction.node.port.close();
    this.practice = null;
  }

  seek(position: number, mix: Mix, looping: boolean) {
    const wasPlaying = this.playing;
    this.pause(position);
    if (this.practice) this.practice.partial = position > mix.start && position < mix.end;
    if (wasPlaying) this.play(position, mix, looping);
  }

  play(position: number, mix: Mix, looping: boolean, countInBpm: number | null = null, stopAfter?: number,
    rehearsalInstrument?: RiffInstrument) {
    this.pause(position);
    this.loop = looping && mix.end - mix.start >= 0.05 ? [mix.start, mix.end] : null;
    if (this.loop && (position < this.loop[0] || position >= this.loop[1])) position = this.loop[0];
    this.offset = position >= this.duration ? 0 : position;
    const correction = this.practice?.correction ?? this.pitchCorrection;
    const lead = this.context.currentTime + 0.035 + (correction?.latency ?? 0);
    const beat = countInBpm ? 60 / countInBpm / this.tempo : 0;
    this.origin = lead + 4 * beat;
    const tempo = this.tempo;
    const timeline = this.practice ? new PracticeTimeline(mix.start, mix.end, this.origin, this.offset,
      this.practice.completed, this.practice.partial, this.practice.settings) : null;
    if (this.practice) this.practice.timeline = timeline;
    rehearsalInstrument ??= this.practice?.riff?.instrument;
    if (rehearsalInstrument) {
      const lapDuration = (mix.end - mix.start) / this.tempo;
      this.riffRehearsal = { instrument: rehearsalInstrument, lapDuration,
        listenUntil: this.origin + lapDuration, endAt: timeline?.rehearsalEnd() ?? this.origin + 4 * lapDuration };
    }
    const start = this.origin - (correction?.latency ?? 0);
    if (beat) this.scheduleCountIn(lead, beat);
    const bus = this.connectOutput(mix);
    if (stopAfter !== undefined) bus.gain.setValueAtTime(0, this.origin + stopAfter);
    if (this.riffRehearsal) bus.gain.setValueAtTime(0, this.riffRehearsal.endAt);
    const destination = correction?.node ?? bus;
    if (correction) {
      // Keep old processor tails inaudible while a seek or restart fills the new latency window.
      const output = this.context.createGain();
      output.gain.value = 0;
      output.gain.setValueAtTime(1, this.origin);
      correction.node.connect(output).connect(bus);
      this.pitchOutput = output;
    }
    if (timeline && correction) {
      // Replace any tempo events left from before a pause or seek, then schedule this run.
      void correction.node.schedule({ outputTime: this.context.currentTime, active: true,
        semitones: this.semitones - 12 * Math.log2(tempo), tonalityHz: 8000 });
      for (const leg of timeline.legs.slice(1)) {
        void correction.node.schedule({ outputTime: leg.at, active: true,
          semitones: this.semitones - 12 * Math.log2(leg.tempo), tonalityHz: 8000 });
      }
    }
    this.nodes = (Object.keys(this.buffers) as TrackId[]).map((stem) => {
      const source = this.context.createBufferSource();
      source.buffer = this.buffers[stem]!;
      source.playbackRate.value = tempo;
      for (const leg of timeline?.legs.slice(1) ?? []) {
        source.playbackRate.setValueAtTime(leg.tempo, leg.at - (correction?.latency ?? 0));
      }
      if (this.loop) {
        source.loop = true;
        [source.loopStart, source.loopEnd] = this.loop;
      }
      const track = connectTrack(this.context, source, destination, mix, stem);
      if (this.rehearsalTrack(stem)) track.gain.gain.value = 0;
      source.start(start, this.offset);
      return track;
    });
    this.playing = true;
    this.startClicks();
    const guide = this.practice?.riff?.guide ?? this.riffGuide;
    if (guide?.start === mix.start && guide.end === mix.end) this.startRiffVoice(guide);
    return this.origin;
  }

  pause(position = this.time) {
    this.riffRehearsal = null;
    this.stopClicks();
    if (this.practice?.timeline && this.playing) {
      const { completed, partial } = this.practice.timeline.progress(this.context.currentTime);
      Object.assign(this.practice, { completed, partial, timeline: null });
    }
    for (const click of this.countIn) {
      click.stop();
      click.disconnect();
    }
    this.countIn = [];
    this.stopPreview();
    this.stopRiffVoice();
    this.nodes.forEach(({ source, gain, pan, eq }) => {
      source.stop();
      source.disconnect();
      gain.disconnect();
      eq.disconnect();
      pan.disconnect();
    });
    this.nodes = [];
    this.output?.disconnect();
    this.output = null;
    this.disconnectLimiter();
    this.monitor?.disconnect();
    this.monitor = null;
    this.analysers = [];
    if (this.pitchOutput) {
      (this.practice?.correction ?? this.pitchCorrection)?.node.disconnect();
      this.pitchOutput.disconnect();
      this.pitchOutput = null;
    }
    this.playing = false;
    this.offset = position;
  }

  setRhythm(rhythm: Rhythm) {
    this.stopClicks();
    this.clicks = rhythm.click ? clickBuffer(this.context, this.duration, rhythm) : null;
    if (this.playing) this.startClicks();
  }

  private stopClicks() {
    this.clickSource?.stop();
    this.clickSource?.disconnect();
    this.clickSource = null;
  }

  private startClicks() {
    if (!this.clicks) return;
    const source = this.context.createBufferSource();
    source.buffer = this.clicks;
    // Clicks bypass pitch processing and follow the audible clock, including tempo steps.
    const at = Math.max(this.origin, this.context.currentTime);
    const timeline = this.practice?.timeline;
    source.playbackRate.value = timeline?.progress(at).tempo ?? this.tempo;
    for (const leg of timeline?.legs ?? []) {
      if (leg.at > at) source.playbackRate.setValueAtTime(leg.tempo, leg.at);
    }
    if (this.loop) {
      source.loop = true;
      [source.loopStart, source.loopEnd] = this.loop;
    }
    source.connect(this.context.destination);
    source.start(at, this.positionAt(at));
    if (this.riffRehearsal) source.stop(this.riffRehearsal.endAt);
    this.clickSource = source;
  }

  dispose() {
    this.stopPractice();
    this.pause();
    this.pitchCorrection?.node.port.close();
    this.pitchCorrection = null;
  }

  private scheduleCountIn(start: number, beat: number) {
    this.countBeat = beat;
    this.countIn = Array.from({ length: 4 }, (_, index) => {
      const at = start + beat * index;
      const click = this.context.createOscillator();
      const gain = this.context.createGain();
      click.frequency.value = index ? 880 : 1320;
      gain.gain.setValueAtTime(0.16, at);
      gain.gain.exponentialRampToValueAtTime(0.001, at + 0.045);
      click.connect(gain).connect(this.context.destination);
      click.onended = () => { click.disconnect(); gain.disconnect(); };
      click.start(at);
      click.stop(at + 0.045);
      return click;
    });
  }

  previewVocal(start: number, end: number, exact = false) {
    const buffer = this.buffers.vocals ?? this.buffers.a_vocals;
    if (!buffer || !(0 <= start && start < end && end <= buffer.duration)) {
      throw new Error("Nie można odsłuchać tego zakresu wokalu.");
    }
    const from = exact ? start : Math.max(0, start - 0.35);
    const to = exact ? end : Math.min(buffer.duration, end + 0.35, from + 4);
    this.playPreview(buffer, from, to);
  }

  previewRiff(instrument: RiffInstrument, start: number, end: number) {
    const buffer = riffBuffer(this.buffers, instrument);
    if (!buffer || start < 0 || start >= Math.min(end, buffer.duration)) return;
    this.playPreview(buffer, start, Math.min(end, buffer.duration));
  }

  previewRiffPitch(pitch: number) {
    const duration = 0.45;
    const rate = this.context.sampleRate;
    const buffer = this.context.createBuffer(1, Math.round(duration * rate), rate);
    addRiffTone(buffer.getChannelData(0), 0, buffer.length, rate, pitch);
    this.playPreview(buffer, 0, buffer.duration);
  }

  setRiffGuide(guide: RiffGuide | null) {
    // The running rehearsal owns its scheduled notes, even if the editor closes.
    if (!this.riffRehearsal) this.stopRiffVoice();
    this.riffGuide = null;
    if (!guide) return;
    const { start, end, notes } = guide;
    const rate = this.context.sampleRate;
    const buffer = this.context.createBuffer(1, Math.ceil((end - start) * rate), rate);
    const samples = buffer.getChannelData(0);
    for (const note of notes) {
      const from = Math.round((note.time - start) * rate);
      const to = Math.min(buffer.length, Math.round((note.time + note.duration - start) * rate));
      addRiffTone(samples, from, to, rate, note.pitch);
    }
    let peak = 0.35;
    for (const sample of samples) peak = Math.max(peak, Math.abs(sample));
    if (peak > 0.35) {
      for (let i = 0; i < samples.length; i++) samples[i] *= 0.35 / peak;
    }
    this.riffGuide = { start, end, buffer };
    if (this.playing && !this.riffRehearsal) this.startRiffVoice(this.riffGuide);
  }

  private startRiffVoice(guide: GuideAudio) {
    if (this.loop && (this.loop[0] !== guide.start || this.loop[1] !== guide.end)) return;
    const correction = this.practice?.correction ?? this.pitchCorrection;
    const latency = correction?.latency ?? 0;
    // All sources feed the stretch processor on its input clock, including a guide enabled mid-play.
    const at = Math.max(this.context.currentTime, this.origin - latency);
    const heardAt = at + latency;
    const timeline = this.practice?.timeline;
    if (timeline && this.practice?.riff) {
      // Schedule each listen lap on the stretch processor's input clock, even in a hidden tab.
      for (const leg of timeline.legs) {
        if (leg.completed % this.practice.settings.repetitions || heardAt >= leg.firstFullAt) continue;
        const from = Math.max(heardAt, leg.at);
        const source = this.context.createBufferSource();
        source.buffer = guide.buffer;
        source.loop = true;
        source.loopEnd = guide.end - guide.start;
        source.playbackRate.value = leg.tempo;
        source.connect(this.practice.correction.node);
        this.trackRiffVoice(source);
        source.start(from - latency, this.positionAt(from) - guide.start);
        source.stop(leg.firstFullAt - latency);
      }
      return;
    }
    if (this.riffRehearsal && heardAt >= this.riffRehearsal.listenUntil) return;
    const position = this.positionAt(heardAt);
    if (position >= guide.end) return;
    const tempo = timeline?.progress(heardAt).tempo ?? this.tempo;
    const source = this.context.createBufferSource();
    source.buffer = guide.buffer;
    source.playbackRate.value = tempo;
    for (const leg of timeline?.legs ?? []) {
      if (leg.at > heardAt) source.playbackRate.setValueAtTime(leg.tempo, leg.at - latency);
    }
    if (this.loop) {
      source.loop = true;
      source.loopEnd = guide.end - guide.start;
    }
    source.connect(correction?.node ?? this.output!);
    this.trackRiffVoice(source);
    source.start(at + Math.max(0, guide.start - position) / tempo, Math.max(0, position - guide.start));
    if (this.riffRehearsal) source.stop(this.riffRehearsal.listenUntil - latency);
  }

  private trackRiffVoice(source: AudioBufferSourceNode) {
    this.riffVoices.add(source);
    source.onended = () => {
      source.disconnect();
      this.riffVoices.delete(source);
    };
  }

  private stopRiffVoice() {
    for (const source of this.riffVoices) {
      source.onended = null;
      source.stop();
      source.disconnect();
    }
    this.riffVoices.clear();
  }

  startVocalTiming(): VocalTiming {
    const buffer = this.buffers.vocals ?? this.buffers.a_vocals;
    if (!buffer) throw new Error("Brak ścieżki wokalu.");
    const { source, started } = this.playPreview(buffer, 0, buffer.duration);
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

  private playPreview(buffer: AudioBuffer, from: number, to: number) {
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

export function riffBuffer(buffers: Buffers, instrument: RiffInstrument) {
  return instrument === "guitar" ? buffers.guitar ?? buffers.b_guitar ?? buffers.c_guitar
    : buffers.bass ?? buffers.a_bass;
}

export async function exportPracticeWav(buffers: Buffers, mix: Mix, fragment: boolean, tempo: number, semitones: number, matchLevel = false, signal?: AbortSignal) {
  signal?.throwIfAborted();
  if (tempo === 1 && semitones === 0) return exportWav(buffers, mix, fragment, matchLevel, signal);
  const { sampleRate, duration } = Object.values(buffers)[0]!;
  const start = fragment ? mix.start : 0;
  const length = (fragment ? mix.end : duration) - start;
  const frames = Math.round(length * sampleRate / tempo);
  const context = new OfflineAudioContext(2, frames + sampleRate, sampleRate);
  if (!context.audioWorklet) throw new Error("Przeglądarka nie obsługuje eksportu ze zmianą tempa.");
  const { default: createStretch } = await import("signalsmith-stretch");
  signal?.throwIfAborted();
  const node = await createStretch(context);
  try {
    await node.schedule({ active: true, semitones: semitones - 12 * Math.log2(tempo), tonalityHz: 8000 });
    const latency = Math.round(await node.latency() * sampleRate);
    signal?.throwIfAborted();
    if (latency > sampleRate) throw new Error("Zbyt duże opóźnienie procesora audio.");
    node.connect(context.destination);
    for (const stem of Object.keys(buffers) as TrackId[]) {
      if (!volume(mix, stem)) continue;
      const source = context.createBufferSource();
      source.buffer = buffers[stem]!;
      source.playbackRate.value = tempo;
      connectTrack(context, source, node, mix, stem);
      source.start(0, start);
      source.stop(length / tempo);
    }
    // OfflineAudioContext has no stop method. Disconnect the expensive
    // processor immediately and discard the result once rendering settles.
    const disconnect = () => node.disconnect();
    signal?.addEventListener("abort", disconnect, { once: true });
    const rendered = await context.startRendering().finally(() => signal?.removeEventListener("abort", disconnect));
    signal?.throwIfAborted();
    return exportWav({ other: rendered }, {
      limiter: mix.limiter,
      tracks: { other: { gain: 1, mute: false, solo: false } },
      start: latency / sampleRate, end: (latency + frames) / sampleRate,
    }, true, matchLevel, signal);
  } finally {
    node.disconnect();
    node.port.close();
  }
}

export async function exportWav(buffers: Buffers, mix: Mix, loopOnly: boolean, matchLevel = false, signal?: AbortSignal) {
  signal?.throwIfAborted();
  const { sampleRate, length } = Object.values(buffers)[0]!;
  const offset = loopOnly ? Math.round(mix.start * sampleRate) : 0;
  const last = loopOnly ? Math.min(length, Math.round(mix.end * sampleRate)) : length;
  const frames = last - offset;
  if (frames <= 0) throw new Error("Wybierz prawidłowy fragment.");
  const tracks = (Object.keys(buffers) as TrackId[]).map((id) => {
    const pan = mix.tracks[id]!.pan ?? 0;
    const angle = Math.abs(pan) * Math.PI / 2;
    const eq = mix.tracks[id]!.eq;
    return { buffer: buffers[id]!, gain: volume(mix, id), pan, cross: Math.sin(angle), direct: Math.cos(angle),
      eqLeft: equalizer(eq, sampleRate), eqRight: equalizer(eq, sampleRate) };
  }).filter(({ gain }) => gain > 0);
  if (tracks.some(({ buffer }) => buffer.sampleRate !== sampleRate || buffer.length !== length)) {
    throw new Error("Ścieżki mają różną długość lub częstotliwość próbkowania.");
  }
  const encoded = new DataView(new ArrayBuffer(44));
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
  // Two passes keep peak normalization without a second full-length stereo buffer.
  const left = new Float32Array(blockFrames);
  const right = new Float32Array(blockFrames);
  const samples = new Float32Array(blockFrames);
  const limiter = mix.limiter ? new StereoLimiter(sampleRate) : null;
  function renderBlock(start: number) {
    const count = Math.min(blockFrames, frames - start);
    left.fill(0);
    right.fill(0);
    for (const { buffer, gain, pan, cross, direct, eqLeft, eqRight } of tracks) {
      // StereoPannerNode's stereo law folds the far channel into the near one.
      buffer.copyFromChannel(samples, 0, offset + start);
      eqLeft(samples, count, start === 0);
      const leftGain = pan > 0 ? direct * gain : gain;
      for (let i = 0; i < count; i++) left[i] += samples[i] * leftGain;
      if (pan > 0) for (let i = 0; i < count; i++) right[i] += samples[i] * gain * cross;
      buffer.copyFromChannel(samples, buffer.numberOfChannels > 1 ? 1 : 0, offset + start);
      eqRight(samples, count, start === 0);
      const rightGain = pan < 0 ? direct * gain : gain;
      for (let i = 0; i < count; i++) right[i] += samples[i] * rightGain;
      if (pan < 0) for (let i = 0; i < count; i++) left[i] += samples[i] * gain * cross;
    }
    limiter?.process(left, right, count, start === 0);
    return count;
  }
  let nextYield = performance.now() + 16;
  async function yieldToBrowser() {
    await new Promise<void>((resolve) => setTimeout(resolve, 0));
    signal?.throwIfAborted();
    nextYield = performance.now() + 16;
  }
  for (let start = 0; start < frames; start += blockFrames) {
    if (performance.now() >= nextYield) await yieldToBrowser();
    const count = renderBlock(start);
    let blockEnergy = 0;
    for (let frame = 0; frame < count; frame++) {
      const l = left[frame], r = right[frame];
      peak = Math.max(peak, Math.abs(l), Math.abs(r));
      if (matchLevel) blockEnergy += (l * l + r * r) / 2;
    }
    if (blockEnergy > count * 1e-5) { // Ignore blocks quieter than −50 dBFS RMS.
      energy += blockEnergy;
      measuredFrames += count;
    }
  }
  const targetRms = 10 ** (-18 / 20);
  const gain = matchLevel && peak > 0
    ? Math.min(measuredFrames ? targetRms / Math.sqrt(energy / measuredFrames) : 1, ceiling / peak, 10 ** (18 / 20))
    : 1 / Math.max(1, peak);
  // Web Audio decodes signed PCM16 in units of 1/32768. Saturate +1
  // explicitly so it never wraps around to the negative endpoint.
  const scale = 32768 * gain;
  const pcm16 = (value: number) => Math.max(-32768, Math.min(32767, Math.round(value * scale)));
  const parts: BlobPart[] = [encoded.buffer];
  const pcm = new DataView(new ArrayBuffer(blockFrames * 4));
  for (let start = 0; start < frames; start += blockFrames) {
    if (performance.now() >= nextYield) await yieldToBrowser();
    const count = renderBlock(start);
    for (let frame = 0; frame < count; frame++) {
      pcm.setInt16(frame * 4, pcm16(left[frame]), true);
      pcm.setInt16(frame * 4 + 2, pcm16(right[frame]), true);
    }
    parts.push(new Blob([new Uint8Array(pcm.buffer, 0, count * 4)]));
  }
  return new Blob(parts, { type: "audio/wav" });
}
