import { useEffect, useRef, useState, type ReactNode } from "react";
import { Fretboard } from "./Fretboard";
import { riffTunings, type Bounds, type RiffInstrument, type RiffNote } from "./riffs";
import { transpose, type Harmony } from "./harmony";
import type { LyricWord } from "./KaraokePanel";
import "./learning.css";

export type LearningTransport = {
  title: string; words: LyricWord[]; tempo: number; semitones: number; playing: boolean;
  toggle: () => void; restart: (countIn: boolean) => void; pause: () => void;
};

type Props = LearningTransport & {
  projectId: string; position: number; bounds: Bounds; notes: RiffNote[]; instrument: RiffInstrument;
  sounding: RiffNote[]; next?: RiffNote; seek: (time: number) => void; close: () => void;
  request: (path: string, init?: RequestInit) => Promise<Response>; children?: ReactNode;
};

function noteLabel(note: RiffNote) {
  return note.string ? `struna ${note.string} · próg ${note.fret}` : `MIDI ${note.pitch}`;
}

export function LearningView({ title, projectId, request, notes, instrument, position, bounds, words, sounding, next,
  playing, tempo, semitones, toggle, restart, pause, seek, close, children }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const ownsFullscreen = useRef(false);
  const [fullscreenError, setFullscreenError] = useState(false);
  async function fullscreen() {
    setFullscreenError(false);
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else {
        await document.documentElement.requestFullscreen();
        ownsFullscreen.current = true;
      }
    } catch { setFullscreenError(true); }
  }
  const [countIn, setCountIn] = useState(false);
  const [changes, setChanges] = useState<Harmony["changes"]>([]);
  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    const controller = new AbortController();
    void request(`/api/projects/${projectId}/harmony`, { signal: controller.signal })
      .then(response => response.json()).then(data => setChanges(data?.changes ?? [])).catch(() => {});
    return () => {
      controller.abort();
      if (ownsFullscreen.current && document.fullscreenElement === document.documentElement)
        void document.exitFullscreen().catch(() => {});
      node.close();
    };
  }, [projectId, request]);
  function exit() { pause(); close(); }
  function jump(direction: number) {
    const destination = direction > 0 ? notes.find(n => n.time > position + 0.001) ?? notes[0]
      : notes.filter(n => n.time < position - 0.001).at(-1) ?? notes.at(-1);
    if (destination) seek(destination.time);
  }
  useEffect(() => {
    function pedal(e: KeyboardEvent) {
      if (!dialog.current?.open) return;
      if (e.altKey || e.ctrlKey || e.metaKey || ![" ", "PageUp", "PageDown"].includes(e.key)) return;
      if (e.key === " " && e.target instanceof HTMLInputElement && e.target.type === "checkbox") return;
      e.preventDefault();
      if (e.repeat) return;
      if (e.key === " ") toggle();
      else jump(e.key === "PageDown" ? 1 : -1);
    }
    document.addEventListener("keydown", pedal);
    return () => document.removeEventListener("keydown", pedal);
  });
  const chord = changes.filter(c => c.time <= position).at(-1);
  const line = words.find(w => w.start <= position && w.end > position)?.line;
  const strings = riffTunings[instrument];
  return <dialog ref={dialog} className="learning" aria-label="Tryb nauki" onCancel={exit}>
    <header><strong>{title}</strong><span>{Math.round(tempo * 100)}%</span>
      {document.fullscreenEnabled && <button onClick={fullscreen}>Pełny ekran</button>}
      {fullscreenError && <span role="alert">Przeglądarka nie pozwoliła zmienić trybu ekranu.</span>}
      <button onClick={exit}>Zamknij</button></header>
    <div className="learn-stage">
      <div className="learn-lyrics">
        {chord && <strong>{transpose(chord.chord, semitones)}</strong>}
        {line !== undefined && <span>{words.filter(w => w.line === line).map(w => w.text).join(" ")}</span>}
      </div>
      {notes.length > 0 && <>
        <Fretboard instrument={instrument} highest={Math.max(...notes.map(n => n.fret ?? 0))} sounding={sounding} next={next} />
        <div className="learn-tab" aria-label="Przewijana tabulatura">
          {strings.map((pitch, i) => <div key={pitch}><b>{i + 1}</b></div>)}
          {(children ? [0] : [0, bounds.end - bounds.start]).map(offset => notes.map((n, i) => {
            const x = (n.time + offset - position) / tempo;
            if (x < -1.25 || x > 3.75 || !n.string) return null;
            return <b key={i} style={{ top: `${(n.string - .5) * 100 / strings.length}%`, left: `${25 + x * 20}%` }}
              aria-current={!offset && sounding.includes(n)}>{n.fret}</b>;
          }))}
        </div>
        <div className="learn-cues">
          <span>Teraz: {sounding.map(noteLabel).join(" / ") || "—"}</span>
          <span>Następna: {next ? noteLabel(next) : "—"}</span>
        </div>
      </>}
      {children}
    </div>
    <footer>
      <input aria-label="Pozycja w ćwiczeniu" type="range" min={bounds.start} max={bounds.end} step="0.001"
        value={position} onChange={e => seek(e.target.valueAsNumber)} />
      {notes.length > 0 && <button aria-label="Poprzednia nuta" onClick={() => jump(-1)}>‹</button>}
      <button className="learn-play" onClick={toggle}>{playing ? "Pauza" : "Odtwórz"}</button>
      {notes.length > 0 && <button aria-label="Następna nuta" onClick={() => jump(1)}>›</button>}
      <button onClick={() => restart(countIn)}>{children ? "Powtórz część" : "Start od A"}</button>
      <label><input type="checkbox" checked={countIn} onChange={e => setCountIn(e.target.checked)} /> Odlicz 4 uderzenia</label>
      <small>Spacja / pedał: graj lub wstrzymaj · PgUp / PgDn: nuty · Esc: wróć</small>
    </footer>
  </dialog>;
}
