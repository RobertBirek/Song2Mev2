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

export function gridFor({ bpm, division, firstBar }: Omit<RiffRhythmSettings, "corrections">, { start, end }: Bounds) {
  if (!(bpm >= 30 && bpm <= 300 && firstBar >= start && firstBar < end)) return null;
  const step = 60 / bpm / division;
  // Treat boundaries exactly on the grid as belonging to the fragment.
  const first = Math.ceil((start - firstBar) / step - 1e-8);
  const last = Math.floor((end - firstBar) / step + 1e-8);
  return first < last ? { step, first, last } : null;
}

export function riffDraftKey(projectId: string, bounds: Bounds, instrument: RiffInstrument, fragmentId: string | null) {
  return JSON.stringify([projectId, bounds.start, bounds.end, instrument, fragmentId]);
}

export const riffTunings = { guitar: [64, 59, 55, 50, 45, 40], bass: [43, 38, 33, 28] };

// On a time-sorted timeline, a new attack stops the previous note on that string.
// Keep the written durations intact for editing, validation and export.
export function soundingEnds(notes: RiffNote[]) {
  const ends = notes.map(note => note.time + note.duration);
  const last = new Map<number, number>();
  notes.forEach((note, i) => {
    if (note.string == null) return;
    const previous = last.get(note.string);
    if (previous !== undefined) ends[previous] = Math.min(ends[previous], note.time);
    last.set(note.string, i);
  });
  return ends;
}

export function positions(instrument: RiffInstrument, pitch: number) {
  return riffTunings[instrument].map((open, index) => ({ string: index + 1, fret: pitch - open }))
    .filter(({ fret }) => Number.isInteger(fret) && fret >= 0 && fret <= 24);
}

export function suggestPositions(instrument: RiffInstrument, notes: RiffNote[], tolerance = .02) {
  const arranged: RiffNote[] = [];
  const ringing = new Map<number, RiffNote>();
  let hand = 3;
  for (const note of notes) {
    for (const [string, prior] of ringing) {
      if (prior.time + prior.duration <= note.time + tolerance) ringing.delete(string);
    }
    const cost = (fret: number) => fret === 0 ? 1 : Math.abs(fret - hand) + fret / 5;
    const visited = new Set<number>();
    // Prefer free strings. If none work, move another finger in this chord
    // to an alternative string, without disturbing earlier sustained notes.
    function assign(target: RiffNote): boolean {
      const choices = positions(instrument, target.pitch).sort((a, b) =>
        Number(ringing.has(a.string)) - Number(ringing.has(b.string)) || cost(a.fret) - cost(b.fret));
      for (const choice of choices) {
        if (visited.has(choice.string)) continue;
        visited.add(choice.string);
        const prior = ringing.get(choice.string);
        if (prior && (prior.time !== note.time || !assign(prior))) continue;
        Object.assign(target, choice);
        ringing.set(choice.string, target);
        return true;
      }
      return false;
    }
    const placed = { ...note };
    assign(placed);
    if (placed.fret) hand = placed.fret;
    arranged.push(placed);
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
