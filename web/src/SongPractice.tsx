import { useEffect, useMemo, useRef, useState } from "react";
import { tempoAt } from "./beat";
import { Player, type Buffers, type Mix } from "./audio";
import { LearningView } from "./LearningView";
import type { LyricWord } from "./KaraokePanel";
import type { Fragment } from "./SavedFragments";
import { soundingEnds, type RiffDraft, type RiffInstrument, type RiffNote } from "./riffs";
import type { Section } from "./sections";
import { songSequence } from "./songPractice";
import { backing } from "./takes";

type Props = {
  projectId: string; title: string; context: AudioContext; buffers: Buffers; mix: Mix;
  parts: Section[]; instrument: RiffInstrument | null; words: LyricWord[]; bpm: number;
  tempo: number; semitones: number; close: () => void;
  request: (path: string, init?: RequestInit) => Promise<Response>;
};

// Beat-derived boundaries and decimal note times can differ by a rounding error.
const tolerance = .000001;

async function practiceNotes(projectId: string, instrument: RiffInstrument, request: Props["request"], signal: AbortSignal) {
  const project = `/api/projects/${projectId}`;
  let failed = false;
  async function read<T>(path: string): Promise<T | null> {
    try {
      return await (await request(path, { signal })).json();
    } catch {
      signal.throwIfAborted();
      failed = true;
      return null;
    }
  }
  const [full, fragments] = await Promise.all([
    read<RiffDraft>(`${project}/tabs/${instrument}`),
    read<Fragment[]>(`${project}/fragments`),
  ]);
  const overrides: Fragment[] = [];
  const riffs = new Map<string, RiffNote>();
  for (const fragment of fragments ?? []) {
    signal.throwIfAborted();
    const draft = await read<RiffDraft>(`${project}/fragments/${fragment.id}/riffs/${instrument}`);
    if (!draft?.notes?.length) continue;
    overrides.push(fragment);
    // Overlapping fragments may contain the same attack. Keep distinct pitches of a chord.
    for (const note of draft.notes) riffs.set(`${Math.round(note.time / tolerance)}:${note.pitch}`, note);
  }
  const notes = [...riffs.values()];
  overrides.sort((a, b) => a.start - b.start);
  let cursor = 0;
  for (const note of (full?.notes ?? []).sort((a, b) => a.time - b.time)) {
    while (overrides[cursor]?.end <= note.time + tolerance) cursor++;
    const start = overrides[cursor]?.start ?? Infinity;
    // A held note from the full tab must also give way to the fragment's rests.
    if (note.time + tolerance >= start) continue;
    notes.push(note.time + note.duration <= start ? note : { ...note, duration: start - note.time });
  }
  return { notes: notes.sort((a, b) => a.time - b.time), failed };
}

export function SongPractice({ projectId, title, context, buffers, mix, parts, instrument, words, bpm,
  tempo, semitones, close, request }: Props) {
  const duration = parts[parts.length - 1].end;
  const sequence = useMemo(() => songSequence(parts, duration), [parts, duration]);
  const track = useMemo(() => {
    const full = { ...mix, start: 0, end: duration };
    return instrument ? backing(full, instrument) : full;
  }, [mix, instrument, duration]);
  const player = useRef<Player | null>(null);
  const [notes, setNotes] = useState<RiffNote[]>([]);
  const [message, setMessage] = useState("Przygotowywanie sesji…");
  const [playing, setPlaying] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const origin = useRef(0);
  const final = elapsed >= duration;
  const position = final ? elapsed - duration : elapsed;
  const at = position + tolerance;
  const index = final ? parts.length : parts.findIndex(p => at < p.end || p.end === duration);
  const part = sequence[index];

  // Two continuous passes on one audio clock. Section boundaries only change the display.
  function play(from: number, count = false) {
    if (!player.current) return;
    if (from >= 2 * duration) { close(); return; }
    const startBpm = mix.rhythm ? tempoAt(mix.rhythm, from % duration) : bpm;
    const at = player.current.play(from % duration, track, true, count ? startBpm : null, (2 * duration - from) / tempo);
    origin.current = at - from / tempo;
    setElapsed(from);
    setPlaying(true);
  }
  function pause() {
    player.current?.pause();
    setPlaying(false);
  }
  useEffect(() => {
    const session = new Player(context, buffers);
    const controller = new AbortController();
    const { signal } = controller;
    async function prepare() {
      await context.resume();
      const correction = await session.prepareTempo(tempo, semitones);
      if (signal.aborted) { correction?.node.port.close(); return; }
      session.semitones = semitones;
      session.setTempo(tempo, correction, track, true);
      const saved = instrument ? await practiceNotes(projectId, instrument, request, signal) : null;
      if (signal.aborted) return;
      setNotes(saved?.notes ?? []);
      player.current = session;
      setMessage(saved?.failed ? "Nie udało się wczytać wszystkich tabulatur." : "");
      play(0);
    }
    void prepare().catch(() => { if (!signal.aborted) setMessage("Nie udało się rozpocząć sesji."); });
    return () => {
      controller.abort();
      session.dispose();
      player.current = null;
    };
  }, [context, buffers, track, projectId, instrument, tempo, semitones, request]);

  useEffect(() => {
    if (!playing) return;
    let frame: number;
    function tick() {
      const time = (context.currentTime - origin.current) * tempo;
      if (time >= duration * 2) { close(); return; }
      setElapsed(previous => Math.max(previous, time));
      frame = requestAnimationFrame(tick);
    }
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, context, tempo, duration, close]);

  const ends = useMemo(() => soundingEnds(notes), [notes]);
  const active = useMemo(() => {
    const visible: RiffNote[] = [];
    for (const [i, note] of notes.entries()) {
      if (note.time + tolerance >= part.end) break;
      // A sustained note is reachable from this section without seeking back into the previous one.
      const time = Math.max(note.time, part.start);
      if (ends[i] <= time + tolerance) continue;
      visible.push(time === note.time && ends[i] === note.time + note.duration
        ? note : { ...note, time, duration: ends[i] - time });
    }
    return visible;
  }, [notes, ends, part]);
  const sounding = active.filter(n => n.time <= at && n.time + n.duration > at);
  const next = active.find(n => n.time > at);
  const offset = final ? duration : 0;
  return <LearningView {...{ projectId, request, title, words, tempo, semitones, position, sounding, next, playing, pause, close }}
    instrument={instrument ?? "guitar"} notes={active} bounds={part}
    seek={time => playing ? play(offset + time) : setElapsed(Math.min(2 * duration - .001, offset + time))}
    toggle={() => playing ? pause() : play(elapsed)} restart={count => play(offset + part.start, count)}>
    <div className="learn-cues"><strong>Etap {index + 1} z {sequence.length} · {part.name}</strong>
      {!final && <button disabled={!player.current} onClick={() => play(part.end)}>Pomiń część</button>}
      {message && <span role="status">{message}</span>}
    </div>
  </LearningView>;
}
