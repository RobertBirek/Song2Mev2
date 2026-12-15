import { useState } from "react";
import type { Buffers } from "./audio";
import type { Rhythm } from "./beat";
import { detectSections, type Section } from "./sections";

type Props = {
  buffers: Buffers;
  rhythm: Rhythm;
  onSelect: (section: Section) => void;
  formatTime: (time: number) => string;
};

function color(name: string) {
  switch (name) {
    case "Intro": return "#75bce9";
    case "Refren": return "#eeaa7d";
    case "Zwrotka": return "#86d9bd";
    case "Solo": return "#e1c66c";
    default: return "#b1a3f0";
  }
}

export function SectionsPanel({ buffers, rhythm, onSelect, formatTime }: Props) {
  const [sections, setSections] = useState<Section[] | null>(null);
  return <details className="rhythm-panel">
    <summary>Części utworu</summary>
    <div className="practice-tempo">
      <button type="button" onClick={() => setSections(detectSections(buffers, rhythm))}>Rozpoznaj części</button>
      <small>{rhythm.bpm} BPM · {rhythm.beats}/4 · Sprawdź siatkę w panelu „Rytm i metronom”.</small>
    </div>
    {sections && (sections.length ? <>
      <p role="status">Proponowany podział. Wybierz część, aby ustawić pętlę A–B i nazwę fragmentu.</p>
      <div className="section-strip" aria-hidden="true">
        {sections.map(s => <span key={s.start} style={{ flex: s.end - s.start, background: color(s.name) }} />)}
      </div>
      <div className="section-list">
        {sections.map(s => <button key={s.start} type="button" style={{ borderLeftColor: color(s.name) }}
          onClick={() => onSelect(s)}>{s.name} <small>{formatTime(s.start)}–{formatTime(s.end)}</small></button>)}
      </div>
    </> : <p role="status">Brak wyraźnych zmian. Ustaw A i B ręcznie lub sprawdź tempo.</p>)}
  </details>;
}
