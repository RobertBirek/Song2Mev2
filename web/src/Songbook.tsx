import { memo, useEffect, useMemo, useRef, useState } from "react";
import type { LyricWord } from "./KaraokePanel";
import type { Harmony } from "./harmony";
import { ChordDiagram } from "./ChordDiagram";
import { recommend } from "./guitar";
import { Tuner } from "./Tuner";
import { arrange, currentIndex, type Sheet } from "./songbook";
import "./songbook.css";

export type SongbookControls = {
  words: LyricWord[];
  title: string;
  playing: boolean;
  recordingOpen: boolean;
  disabled: boolean;
  toggle: () => void;
  download: (blob: Blob, name: string) => void;
};
type Props = SongbookControls & {
  time: number; semitones: number; changes: Harmony["changes"]; seek: (time: number, leaveLoop?: boolean) => void;
};

const Lines = memo(function Lines({ sheet, seek }: { sheet: Sheet; seek: Props["seek"] }) {
  return sheet.lines.map((line, i) => <div className="sheet-line" key={i}>
    {line.map(({ parts, word }, j) => <div className="sheet-cell" key={j}
      style={{ gridTemplateColumns: `repeat(${parts.length}, minmax(0, auto))` }}>
      {parts.map(part => <div key={part.offset}>{part.markers.map(m => <button key={m.index} data-marker={m.index} type="button"
        className={m.chord ? "sheet-chord" : "sheet-rest"} aria-label={m.chord ? undefined : "Brak rozpoznanego akordu"}
        onClick={() => seek(m.time, true)}>{m.chord || "—"}</button>)}</div>)}
      {word && <button className="sheet-word" type="button" aria-label={word.text} onClick={() => seek(word.start, true)}>
        {parts.map(part => <span key={part.offset}>{part.text}</span>)}</button>}
    </div>)}
  </div>);
});

export function Songbook({ title, words, changes, semitones, time, seek, toggle, playing, recordingOpen, disabled, download }: Props) {
  const [guitar, setGuitar] = useState(true);
  const [fret, setFret] = useState(0);
  const [easy, setEasy] = useState(false);
  const [follow, setFollow] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState("");
  const capo = guitar ? fret : 0;
  const sheet = useMemo(() => arrange(words, changes, semitones, capo), [words, changes, semitones, capo]);
  const suggestion = useMemo(() => sheet.markers.some(m => m.sound)
    ? recommend(sheet.markers.map(m => m.sound)) : null, [sheet]);
  const current = currentIndex(sheet.markers, time);
  const next = useMemo(() => sheet.markers.findIndex(m => m.index > current && !!m.chord), [sheet, current]);

  async function exportPdf() {
    setExporting(true);
    setError("");
    try {
      const { songbookPdf } = await import("./songbookPdf");
      download(await songbookPdf(sheet, title, guitar, capo, semitones), `${title}-śpiewnik.pdf`);
    } catch {
      setError("Nie udało się przygotować PDF. Sprawdź połączenie i spróbuj ponownie.");
    } finally { setExporting(false); }
  }

  return <section className="songbook" aria-label="Śpiewnik">
    <header><h3>{title}</h3>
      <button type="button" disabled={exporting || !sheet.cells.length} onClick={exportPdf}>
        {exporting ? "Tworzenie PDF…" : "Pobierz PDF"}</button></header>
    {error && <p role="alert">{error}</p>}
    <div className="sheet-controls">
      <button type="button" className="primary" disabled={disabled} onClick={toggle}>
        {playing ? "Wstrzymaj utwór" : "Graj utwór"}</button>
      <select aria-label="Instrument śpiewnika" value={guitar ? "guitar" : "piano"}
        onChange={e => setGuitar(e.target.value === "guitar")}>
        <option value="guitar">Gitara</option><option value="piano">Pianino</option>
      </select>
      {guitar && <label>Kapodaster <select value={fret} onChange={e => setFret(Number(e.target.value))}>
        {Array.from({ length: 12 }, (_, i) => <option value={i} key={i}>{i || "Brak"}</option>)}
      </select></label>}
      {guitar && suggestion !== null && <>
        <button type="button" onClick={() => { setFret(suggestion); setEasy(true); }}>Dobierz kapodaster</button>
        <label><input type="checkbox" checked={easy} onChange={e => setEasy(e.target.checked)} /> Łatwiejsze chwyty</label>
      </>}
      <label><input type="checkbox" checked={follow} onChange={e => setFollow(e.target.checked)} /> Autoprzewijanie</label>
    </div>
    {guitar && !recordingOpen && !playing && <Tuner />}
    {guitar && suggestion !== null && <p>Propozycja: {suggestion ? `kapodaster na ${suggestion}. progu` : "bez kapodastra"}.
      {" "}Dobór włączy łatwiejsze chwyty i zachowa tonację odsłuchu.</p>}
    {!words.length && <p>Dodaj tekst i czasy słów w panelu „Karaoke”.</p>}
    {!sheet.markers.some(m => m.chord) ? <p>W panelu „Tonacja i akordy” rozpoznaj lub wpisz akordy.</p> :
      <div className="sheet-diagrams">{[current, next].map((index, i) =>
        <ChordDiagram key={i} next={!!i} guitar={guitar} easy={easy} chord={sheet.markers[index]?.chord ?? ""}
          sound={sheet.markers[index]?.sound ?? ""} />)}</div>}
    <FollowSheet {...{ sheet, seek, time, follow, current, next }} />
    <small>Kliknij słowo lub akord, aby przejść do tego miejsca. Przejście poza A–B wyłączy pętlę.{guitar && " × pomiń strunę · ○ pusta struna."}
      {capo > 0 && " Chwyty i progi liczone od kapodastra."}</small>
  </section>;
}

export function FollowSheet({ sheet, seek, time, follow, current, next, size }: {
  sheet: Sheet; seek: Props["seek"]; time: number; follow: boolean; current: number; next: number; size?: number;
}) {
  const lines = useRef<HTMLDivElement>(null);
  const started = currentIndex(sheet.cells, time);
  const firstActive = currentIndex(sheet.ends, time) + 1;
  const singing = firstActive <= started;
  const cell = singing ? firstActive : started;

  // Only update the active elements, not the entire lyric sheet on every audio frame.
  useEffect(() => {
    const root = lines.current!;
    const now = root.querySelector(`[data-marker="${current}"]`);
    const upcoming = root.querySelector(`[data-marker="${next}"]`);
    now?.setAttribute("aria-current", "true");
    upcoming?.classList.add("next");
    return () => { now?.removeAttribute("aria-current"); upcoming?.classList.remove("next"); };
  }, [sheet, current, next]);

  useEffect(() => {
    const root = lines.current!;
    const item = root.getElementsByClassName("sheet-cell")[cell] as HTMLElement | undefined;
    if (singing) item?.classList.add("singing");
    if (follow) root.scrollTop = item ? item.offsetTop - root.clientHeight / 3 : 0;
    return () => item?.classList.remove("singing");
  }, [sheet, cell, singing, follow, size]);
  return <div ref={lines} className="sheet-lines" style={{ fontSize: size }} tabIndex={0}>
    <Lines sheet={sheet} seek={seek} />
  </div>;
}
