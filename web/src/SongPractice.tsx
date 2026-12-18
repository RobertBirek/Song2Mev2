import { useEffect, useMemo, useRef, useState } from "react";
import { tempoAt } from "./beat";
import { Player, type Buffers, type Mix } from "./audio";
import { LearningView } from "./LearningView";
import type { LyricWord } from "./KaraokePanel";
import type { Fragment } from "./SavedFragments";
import type { RiffInstrument, RiffNote } from "./riffs";
import type { Section } from "./sections";
import { songSequence } from "./songPractice";
import { backing } from "./takes";

type Props = {
  projectId: string; title: string; context: AudioContext; buffers: Buffers; mix: Mix;
  parts: Section[]; instrument: RiffInstrument | null; words: LyricWord[]; bpm: number;
  tempo: number; semitones: number; close: () => void;
  request: (path: string, init?: RequestInit) => Promise<Response>;
};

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
  const index = final ? parts.length : Math.max(0, parts.findIndex(p => position < p.end));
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
      let failed = false;
      if (instrument) {
        const path = `/api/projects/${projectId}/fragments`;
        const saved: RiffNote[] = [];
        try {
          const fragments: Fragment[] = await (await request(path, { signal })).json();
          for (const fragment of fragments) {
            signal.throwIfAborted();
            const draft = await (await request(`${path}/${fragment.id}/riffs/${instrument}`, { signal })).json();
            if (draft?.notes) saved.push(...draft.notes);
          }
        } catch { failed = true; }
        if (signal.aborted) return;
        setNotes(saved.sort((a, b) => a.time - b.time));
      }
      player.current = session;
      setMessage(failed ? "Nie udało się wczytać wszystkich tabulatur." : "");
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

  const active = useMemo(() => notes.filter(n => n.time >= part.start && n.time < part.end), [notes, part]);
  const current = active.find(n => n.time <= position && n.time + n.duration > position);
  const next = active.find(n => n.time > position);
  const offset = final ? duration : 0;
  return <LearningView {...{ projectId, request, title, words, tempo, semitones, position, current, next, playing, pause, close }}
    instrument={instrument ?? "guitar"} notes={active} bounds={part}
    seek={time => playing ? play(offset + time) : setElapsed(Math.min(2 * duration - .001, offset + time))}
    toggle={() => playing ? pause() : play(elapsed)} restart={count => play(offset + part.start, count)}>
    <div className="learn-cues"><strong>Etap {index + 1} z {sequence.length} · {part.name}</strong>
      {!final && <button disabled={!player.current} onClick={() => play(part.end)}>Pomiń część</button>}
      {message && <span role="status">{message}</span>}
    </div>
  </LearningView>;
}
