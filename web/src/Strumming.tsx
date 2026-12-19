import { useMemo, useState } from "react";
import { beatTimes, type Rhythm } from "./beat";
import { detectStrokes, envelope, type Stroke } from "./musicTiming";
import { currentIndex } from "./songbook";

type Props = { audio: AudioBuffer; rhythm: Rhythm; time: number };

export function Strumming({ audio, rhythm, time }: Props) {
  const [levels, setLevels] = useState<Float32Array | null>(null);
  const { bpm, anchor, beats } = rhythm;
  if (!levels) return <button type="button" onClick={() => setLevels(envelope(audio))}>Rozpoznaj bicie</button>;
  return <Pattern key={`${bpm}:${anchor}:${beats}:${JSON.stringify(rhythm.changes ?? [])}`} levels={levels} rhythm={rhythm} time={time}
    duration={audio.duration} close={() => setLevels(null)} />;
}

function Pattern({ levels, time, rhythm, duration, close }: {
  levels: Float32Array; time: number; rhythm: Rhythm; duration: number; close: () => void;
}) {
  const { beats } = rhythm;
  const ticks = useMemo(() => beatTimes(rhythm, duration, 2), [rhythm, duration]);
  const strokes = useMemo(() => detectStrokes(levels, rhythm, ticks), [levels, rhythm, ticks]);
  const [edits, setEdits] = useState(new Map<number, Stroke | null>());
  const count = beats * 2;
  const cursor = currentIndex(ticks, time + 1e-8);
  const bpm = ticks[cursor]?.bpm ?? rhythm.bpm;
  const now = ticks[cursor]?.slot ?? (ticks[0]?.slot ?? 0) - 1;
  const bar = Math.floor(now / count);
  const slots = Array.from({ length: count }, (_, n) => {
    const i = bar * count + n;
    const available = ticks[cursor + i - now]?.slot === i;
    return { i, available, stroke: edits.has(i) ? edits.get(i) : strokes.get(i) };
  });
  return <div className="strum">
    <div>
      <button type="button" disabled={!edits.size} onClick={() => setEdits(new Map())}>Przywróć wykryte bicie</button>
      <button type="button" onClick={close}>Ukryj bicie</button></div>
    <section aria-label="Bicie gitarowe" style={{ gridTemplateColumns: `repeat(${count}, minmax(0, 1fr))` }}>
      <strong>{bar >= 0 ? `Takt ${bar + 1}` : `Przedtakt ${-bar}`} · {beats}/4 · {bpm} BPM</strong>
      {slots.map(({ i, available, stroke }, n) => {
        const beat = Math.floor(n / 2) + 1;
        const label = !stroke ? "pauza" : (stroke.direction === "↓" ? "w dół" : "w górę") + (stroke.accent ? ", akcent" : "");
        return <button type="button" key={i} aria-current={available && i === now} disabled={!available}
          aria-label={`${beat}${n % 2 ? " i" : ""}: ${label}`} onClick={() => {
            const next: Stroke | null = !stroke ? { direction: "↓", accent: false }
              : stroke.direction === "↓" ? { direction: "↑", accent: stroke.accent }
              : stroke.accent ? null : { direction: "↓", accent: true };
            setEdits(new Map(edits).set(i, next));
          }}>
          {n % 2 ? "i" : beat}<b>{stroke?.direction ?? "–"}</b>{stroke?.accent ? "›" : " "}
        </button>;
      })}
      {!slots.some(s => s.stroke) && <small>Brak wyraźnych uderzeń w tym takcie.</small>}
    </section>
    <small>› akcent · – pauza. Kierunek to propozycja według ósemek. Klikaj pola, aby zmienić bicie.
      Korekty znikają po zamknięciu lub zmianie siatki. BPM i początek taktu ustaw w „Rytm i metronom”.</small>
  </div>;
}
