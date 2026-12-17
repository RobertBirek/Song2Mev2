import { useMemo, useState } from "react";
import type { Rhythm } from "./beat";
import { detectStrokes, envelope, type Stroke } from "./musicTiming";

type Props = { audio: AudioBuffer; rhythm: Rhythm; time: number };

export function Strumming({ audio, rhythm, time }: Props) {
  const [levels, setLevels] = useState<Float32Array | null>(null);
  const { bpm, anchor, beats } = rhythm;
  if (!levels) return <button type="button" onClick={() => setLevels(envelope(audio))}>Rozpoznaj bicie</button>;
  return <Pattern key={`${bpm}:${anchor}:${beats}`} levels={levels} rhythm={rhythm} time={time}
    duration={audio.duration} close={() => setLevels(null)} />;
}

function Pattern({ levels, time, rhythm, duration, close }: {
  levels: Float32Array; time: number; rhythm: Rhythm; duration: number; close: () => void;
}) {
  const { bpm, anchor, beats } = rhythm;
  const strokes = useMemo(() => detectStrokes(levels, rhythm), [levels, rhythm]);
  const [edits, setEdits] = useState(new Map<number, Stroke | null>());
  const count = beats * 2, step = 30 / bpm;
  const now = Math.floor((Math.min(time, duration - .0001) - anchor) / step + 1e-8);
  const bar = Math.floor(now / count);
  const slots = Array.from({ length: count }, (_, n) => {
    const i = bar * count + n;
    const at = anchor + i * step;
    return { i, at, stroke: edits.has(i) ? edits.get(i) : strokes.get(i) };
  });
  return <div className="strum">
    <div>
      <button type="button" disabled={!edits.size} onClick={() => setEdits(new Map())}>Przywróć wykryte bicie</button>
      <button type="button" onClick={close}>Ukryj bicie</button></div>
    <section aria-label="Bicie gitarowe" style={{ gridTemplateColumns: `repeat(${count}, minmax(0, 1fr))` }}>
      <strong>{bar >= 0 ? `Takt ${bar + 1}` : `Przedtakt ${-bar}`} · {beats}/4 · {bpm} BPM</strong>
      {slots.map(({ i, at, stroke }, n) => {
        const beat = Math.floor(n / 2) + 1;
        const label = !stroke ? "pauza" : (stroke.direction === "↓" ? "w dół" : "w górę") + (stroke.accent ? ", akcent" : "");
        return <button type="button" key={i} aria-current={i === now} disabled={at < 0 || at >= duration}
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
