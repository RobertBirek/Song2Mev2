import { useState } from "react";
import type { Mix, TrackId } from "./audio";
import { bands, flatEq } from "./mixEffects";

type Props = {
  mix: Mix;
  stems: TrackId[];
  label: (id: TrackId) => string;
  busy: boolean;
  onEq: (id: TrackId, values: number[]) => void;
  onLimit: (enabled: boolean) => void;
};

const db = (value: number) => `${value > 0 ? "+" : ""}${value} dB`;

export function MixEffectsPanel({ mix, stems, label, busy, onEq, onLimit }: Props) {
  const [selected, setSelected] = useState(stems[0]);
  const [open, setOpen] = useState(false);
  const stem = stems.includes(selected) ? selected : stems[0];
  const values = mix.tracks[stem]?.eq ?? flatEq;
  const modified = stems.filter(id => mix.tracks[id]?.eq?.some(value => value !== 0));
  return <section className="mix-effects" aria-label="Brzmienie miksu">
    <div className="effects-heading">
      <button type="button" aria-expanded={open} aria-controls="track-equalizer" onClick={() => setOpen(!open)}>
        <span aria-hidden="true">{open ? "▾" : "▸"}</span> Korektor ścieżek
        {modified.length > 0 && <span className="eq-count">{modified.length}</span>}
      </button>
      <label><input type="checkbox" checked={!!mix.limiter} disabled={busy}
        onChange={event => onLimit(event.target.checked)} /> Limiter stereo <small>−1 dBFS</small></label>
    </div>
    <div id="track-equalizer" hidden={!open}>
      <div className="eq-select">
        <label>Ścieżka <select aria-label="Ścieżka korektora" value={stem}
          onChange={event => setSelected(event.target.value as TrackId)}>
          {stems.map(id => <option value={id} key={id}>{label(id)}{modified.includes(id) ? " · EQ" : ""}</option>)}
        </select></label>
        <button type="button" disabled={!modified.includes(stem)} onClick={() => onEq(stem, [...flatEq])}>Wyzeruj EQ</button>
      </div>
      <div className="eq-bands">
        {bands.map((hz, index) => {
          const frequency = hz < 1000 ? `${hz} Hz` : `${hz / 1000} kHz`;
          return <label key={hz}>
            <output>{db(values[index])}</output>
            <input type="range" min="-12" max="12" step="1" value={values[index]}
              aria-label={`${label(stem)} · ${frequency}`} aria-valuetext={db(values[index])}
              onChange={event => onEq(stem, values.map((value, i) => i === index ? Number(event.target.value) : value))} />
            <span>{frequency}</span>
          </label>;
        })}
      </div>
      <p>Korektor zmienia wybraną ścieżkę. Limiter ogranicza szczyty całego miksu w odsłuchu i eksporcie. Osobne pliki WAV pozostają bez zmian.</p>
    </div>
  </section>;
}
