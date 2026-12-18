export type RiffInstrument = "guitar" | "bass";
export type Bounds = { start: number; end: number };
export type RiffNote = {
  time: number;
  duration: number;
  pitch: number;
  string: number | null;
  fret: number | null;
};

export type RhythmCorrection = { start: number; length: number };
export type RiffRhythmSettings = {
  bpm: number;
  beats: number;
  division: number;
  firstBar: number;
  corrections: (RhythmCorrection | null)[];
};
export type RiffDraft = { notes: RiffNote[]; rhythm?: RiffRhythmSettings };

export function riffDraftKey(projectId: string, bounds: Bounds, instrument: RiffInstrument, fragmentId: string | null) {
  return JSON.stringify([projectId, bounds.start, bounds.end, instrument, fragmentId]);
}

export const riffTunings = { guitar: [64, 59, 55, 50, 45, 40], bass: [43, 38, 33, 28] };

export function positions(instrument: RiffInstrument, pitch: number) {
  return riffTunings[instrument].map((open, index) => ({ string: index + 1, fret: pitch - open }))
    .filter(({ fret }) => Number.isInteger(fret) && fret >= 0 && fret <= 24);
}

export function suggestPositions(instrument: RiffInstrument, notes: RiffNote[], tolerance = .02) {
  const arranged: RiffNote[] = [];
  const ends = new Map<number, number>();
  let hand = 3;
  for (const note of notes) {
    const choices = positions(instrument, note.pitch).filter(({ string }) =>
      (ends.get(string) ?? 0) <= note.time + tolerance);
    const cost = (fret: number) => fret === 0 ? 1 : Math.abs(fret - hand) + fret / 5;
    choices.sort((a, b) => cost(a.fret) - cost(b.fret));
    const position = choices[0];
    if (position) ends.set(position.string, note.time + note.duration);
    if (position && position.fret) hand = position.fret;
    arranged.push({ ...note, ...position });
  }
  return arranged;
}

export function stringConflict(notes: RiffNote[]) {
  const ends = new Map<number, number>();
  for (const note of [...notes].sort((a, b) => a.time - b.time)) {
    if (note.string === null) continue;
    if ((ends.get(note.string) ?? 0) > note.time + .000001) return note;
    ends.set(note.string, note.time + note.duration);
  }
}

// Each 24 s window owns attacks in [start, end). Context on both sides
// keeps a ringing note from becoming a fresh attack at the boundary.
export function appendWindow(notes: RiffNote[], detected: RiffNote[], core: Bounds) {
  const last = new Map<number, RiffNote>();
  for (const note of notes) last.set(note.pitch, note);
  for (const note of detected) {
    if (note.time >= core.end) continue;
    const prior = last.get(note.pitch);
    if (prior && prior.time + prior.duration > note.time) {
      if (note.time < core.start || note.time - prior.time < .06) {
        prior.duration = Math.min(30, Math.max(prior.duration, note.time + note.duration - prior.time));
        continue;
      }
      prior.duration = note.time - prior.time;
    }
    if (note.time < core.start) continue;
    notes.push(note);
    last.set(note.pitch, note);
  }
}

export function validRiffNote(note: RiffNote, bounds: Bounds, instrument: RiffInstrument) {
  return Number.isInteger(note.pitch) && note.pitch >= 0 && note.pitch <= 127 &&
    Number.isFinite(note.time) && note.time >= bounds.start &&
    note.duration > 0 && note.time + note.duration <= bounds.end + 0.000001 &&
    ((note.string === null && note.fret === null) || positions(instrument, note.pitch)
      .some(({ string, fret }) => note.string === string && note.fret === fret));
}

export function hasOverlappingPitch(notes: RiffNote[]) {
  const ends = new Map<number, number>();
  for (const note of [...notes].sort((a, b) => a.time - b.time)) {
    if (note.time < (ends.get(note.pitch) ?? 0) - 0.000001) return true;
    ends.set(note.pitch, note.time + note.duration);
  }
  return false;
}

export async function riffSamples(buffer: AudioBuffer, { start, end }: Bounds) {
  const rate = 22050;
  const context = new OfflineAudioContext(1, Math.max(1, Math.round((end - start) * rate)), rate);
  const source = context.createBufferSource();
  source.buffer = buffer;
  source.connect(context.destination);
  source.start(0, start, end - start);
  const result = await context.startRendering();
  return result.getChannelData(0);
}

export async function exportRiffMidi(notes: RiffNote[], start: number, instrument: RiffInstrument) {
  const { Midi } = await import("@tonejs/midi");
  const midi = new Midi();
  const track = midi.addTrack();
  track.instrument.number = instrument === "bass" ? 33 : 24;
  for (const note of notes) {
    track.addNote({ midi: note.pitch, time: note.time - start, duration: note.duration, velocity: 0.8 });
  }
  return new Blob([new Uint8Array(midi.toArray())], { type: "audio/midi" });
}
