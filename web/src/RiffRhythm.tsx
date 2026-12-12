import { memo, useState } from "react";
import { positions } from "./riffs";
import type { Bounds, RiffInstrument, RiffNote } from "./riffs";
import { riffMusicXml } from "./riffMusicXml";
import type { ScoreNote } from "./riffMusicXml";

type Settings = { bpm: number; beats: number; division: number; firstBar: number };
type RhythmNote = { start: number; length: number };
type Props = {
  notes: RiffNote[];
  bounds: Bounds;
  instrument: RiffInstrument;
  seek: (time: number) => void;
  download: (blob: Blob, name: string) => void;
  disabled: boolean;
  valid: boolean;
};

function gridFor({ bpm, division, firstBar }: Settings, { start, end }: Bounds) {
  if (!(bpm >= 30 && bpm <= 300 && firstBar >= start && firstBar < end)) return null;
  const step = 60 / bpm / division;
  // Treat boundaries exactly on the grid as belonging to the fragment.
  const first = Math.ceil((start - firstBar) / step - 1e-8);
  const last = Math.floor((end - firstBar) / step + 1e-8);
  return first < last ? { step, first, last } : null;
}

function positionLabel(position: number, { beats, division }: Settings) {
  const stepsPerBar = beats * division;
  const bar = Math.floor(position / stepsPerBar);
  const inside = position - bar * stepsPerBar;
  const beat = Math.floor(inside / division) + 1;
  const subdivision = inside % division;
  const label = bar === -1 ? "Przedtakt" : `Takt ${bar >= 0 ? bar + 1 : bar}`;
  return `${label} · ${beat}${subdivision ? ` + ${subdivision}/${division}` : ""}`;
}

export const RiffRhythm = memo(function RiffRhythm({ notes, bounds, instrument, seek, download, disabled, valid }: Props) {
  const [settings, setSettings] = useState<Settings>({ bpm: 120, beats: 4, division: 2, firstBar: bounds.start });
  const [opened, setOpened] = useState(false);
  const [adjustments, setAdjustments] = useState<ReadonlyMap<RiffNote, RhythmNote>>(new Map());
  const grid = gridFor(settings, bounds);
  const rows = opened && grid ? notes.flatMap((note, index) => {
    if (!Number.isFinite(note.time) || note.time < bounds.start || note.time >= bounds.end ||
      !Number.isFinite(note.duration) || note.duration <= 0) return [];
    const toStep = (seconds: number) => Math.round((seconds - settings.firstBar) / grid.step);
    const start = Math.max(grid.first, Math.min(grid.last - 1, toStep(note.time)));
    const end = Math.min(grid.last, toStep(note.time + note.duration));
    const rhythm = adjustments.get(note) ?? { start, length: Math.max(1, end - start) };
    return [{ note, number: index + 1, rhythm }];
  }) : [];
  const score = rows.flatMap(({ note, rhythm }): ScoreNote[] => {
    const fingering = note.string !== null && note.fret !== null
      ? { string: note.string, fret: note.fret } : positions(instrument, note.pitch)[0];
    return fingering ? [{ ...rhythm, pitch: note.pitch, ...fingering }] : [];
  }).sort((a, b) => a.start - b.start);
  const missing = !valid || score.length !== notes.length;
  const overlap = score.some((note, index) => index > 0 && score[index - 1].start + score[index - 1].length > note.start);

  function change(key: keyof Settings, value: number) {
    setSettings((current) => ({ ...current, [key]: value }));
    setAdjustments(new Map());
  }

  function adjust(note: RiffNote, rhythm: RhythmNote) {
    setAdjustments((current) => new Map(current).set(note, rhythm));
  }

  return <details onToggle={(event) => setOpened(event.currentTarget.open)}>
    <summary>Siatka rytmiczna</summary>
    {opened && <>
      <p>Ustaw tempo, metrum i początek pierwszego taktu na osi utworu. Podgląd zaokrągla wejścia i końce nut do siatki.
        MusicXML korzysta z siatki; zapis tabulatury i eksport MIDI nadal używają czasów z edytora nut.
        Zmiana ustawień przelicza podgląd od nowa.</p>
      <fieldset className="riff-editor" disabled={disabled}>
        <div className="practice-tempo">
          <label>BPM siatki <input aria-label="BPM siatki" type="number" min="30" max="300" step="any"
            value={Number.isFinite(settings.bpm) ? settings.bpm : ""}
            onChange={(event) => change("bpm", event.target.valueAsNumber)} /></label>
          <label>Metrum siatki <select aria-label="Metrum siatki" value={settings.beats}
            onChange={(event) => change("beats", Number(event.target.value))}>
            {[2, 3, 4].map((beats) => <option key={beats} value={beats}>{beats}/4</option>)}
          </select></label>
          <label>Początek pierwszego taktu <input aria-label="Początek pierwszego taktu" type="number"
            min={bounds.start} max={bounds.end} step="any"
            value={Number.isFinite(settings.firstBar) ? settings.firstBar : ""}
            onChange={(event) => change("firstBar", event.target.valueAsNumber)} /> s</label>
          <label>Podział siatki <select aria-label="Podział siatki" value={settings.division}
            onChange={(event) => change("division", Number(event.target.value))}>
            <option value="2">Ósemki</option><option value="4">Szesnastki</option>
          </select></label>
        </div>
        {!grid && <p>Wpisz BPM od 30 do 300 i początek taktu w obrębie A–B. Fragment musi obejmować co najmniej jeden krok siatki.</p>}
        {!notes.length && <p>Dodaj lub rozpoznaj nuty, aby zobaczyć podgląd rytmu.</p>}
        {grid && notes.length > 0 && <>
          <button type="button" disabled={missing || overlap} onClick={() => {
            const xml = riffMusicXml({ ...settings, first: grid.first, last: grid.last, instrument, notes: score });
            download(new Blob([xml], { type: "application/vnd.recordare.musicxml+xml" }), "fragment.musicxml");
          }}>Pobierz MusicXML</button>
          {missing && <p>Przed eksportem popraw czasy lub wysokości nut w edytorze. Każda nuta musi mieć pozycję w stroju standardowym.</p>}
          {overlap && <p>MusicXML obsługuje jedną linię melodyczną. Przesuń lub skróć nakładające się nuty na siatce.</p>}
        </>}
        {grid && notes.length > 0 && <div className="riff-table"><table aria-label="Podgląd rytmu">
          <caption>Położenie w taktach · 1 krok to {settings.division === 2 ? "ósemka" : "szesnastka"}</caption>
          <thead><tr>{["Nuta / MIDI", "Oryginał (s)", "Na siatce", "Czas na siatce (s)", "Długość (kroki)", "Porównaj w nagraniu"]
            .map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
          <tbody>{rows.map(({ note, number, rhythm }) => {
            const snapped = Math.max(bounds.start, settings.firstBar + rhythm.start * grid.step);
            return <tr key={number}>
              <th scope="row">{number} / {Number.isFinite(note.pitch) ? note.pitch : "—"}</th>
              <td>{note.time.toFixed(3)}</td>
              <td>{positionLabel(rhythm.start, settings)}{" "}
                <button type="button" aria-label={`Przesuń nutę ${number} wcześniej`} disabled={rhythm.start <= grid.first}
                  onClick={() => adjust(note, { ...rhythm, start: rhythm.start - 1 })}>←</button>{" "}
                <button type="button" aria-label={`Przesuń nutę ${number} później`} disabled={rhythm.start + rhythm.length >= grid.last}
                  onClick={() => adjust(note, { ...rhythm, start: rhythm.start + 1 })}>→</button>
              </td>
              <td>{snapped.toFixed(3)}</td>
              <td><input aria-label={`Długość na siatce nuty ${number}`} type="number" step="1" min="1"
                max={grid.last - rhythm.start} value={rhythm.length} onChange={(event) => {
                  const length = event.target.valueAsNumber;
                  if (Number.isInteger(length) && length >= 1 && rhythm.start + length <= grid.last) {
                    adjust(note, { ...rhythm, length });
                  }
                }} /></td>
              <td>
                <button type="button" aria-label={`Przejdź do oryginału nuty ${number}`} onClick={() => seek(note.time)}>Oryginał</button>{" "}
                <button type="button" aria-label={`Przejdź do nuty ${number} na siatce`} onClick={() => seek(snapped)}>Siatka</button>
              </td>
            </tr>;
          })}</tbody>
        </table></div>}
        {adjustments.size > 0 && <button type="button" onClick={() => setAdjustments(new Map())}>Skasuj korekty siatki</button>}
      </fieldset>
    </>}
  </details>;
});
