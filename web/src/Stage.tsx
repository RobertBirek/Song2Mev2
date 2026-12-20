import { useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import type { Harmony } from "./harmony";
import type { LyricWord } from "./KaraokePanel";
import { FollowSheet } from "./Songbook";
import { arrange, currentIndex } from "./songbook";
import "./stage.css";
import { Maximize, Minus, Pause, Play, Plus, SkipBack, SkipForward, RotateCcw, X } from "lucide-react";
import { IconButton } from "./IconButton";

const tempos = [1, 0.9, 0.75, 0.6];
const keys = Array.from({ length: 13 }, (_, i) => i - 6);
const frets = Array.from({ length: 12 }, (_, i) => i);
const previousKeys = ["PageUp", "ArrowLeft", "ArrowUp", "MediaTrackPrevious"];
const nextKeys = ["PageDown", "ArrowRight", "ArrowDown", "MediaTrackNext"];
export type Sound = { tempo: number; semitones: number; capo: number };
export type Concert = Sound & {
  auto: boolean; count: boolean; size: number; autoplay: boolean; simple?: boolean; follow?: boolean;
};
export function readSound(id: string, tempo = 1, semitones = 0): Sound {
  try {
    const saved = JSON.parse(localStorage.getItem(`song2me-stage:${id}`) ?? "null");
    if (tempos.includes(saved?.tempo) && keys.includes(saved.semitones) && frets.includes(saved.capo)) return saved;
  } catch { /* Use the mixer if storage is unavailable. */ }
  return { tempo, semitones, capo: 0 };
}

export type StageControls = {
  concert: Concert; title: string; project: string; words: LyricWord[]; playing: boolean;
  position: string; previous?: string; next?: string; beats: number; busy: string; error: string;
  move: (direction: number, autoplay: boolean) => void; toggle: () => void; exit: () => void;
  cancel?: () => void; update: (settings: Concert) => void;
};
type Props = StageControls & {
  changes: Harmony["changes"]; ready: boolean; time: number; duration: number;
  seek: (time: number, leaveLoop?: boolean) => void;
};

const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

export function Stage({ concert, title, project, words, playing, position, previous, next, beats, busy, error,
  move, toggle, exit, cancel, update, changes, ready, time, duration, seek }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [notice, setNotice] = useState("");
  const { tempo, semitones, capo, auto, count, size, simple = false, follow = true } = concert;
  const sheet = useMemo(() => arrange(words, changes, semitones, capo), [words, changes, semitones, capo]);
  const current = currentIndex(sheet.markers, time);
  const upcoming = useMemo(() => sheet.markers.findIndex(m => m.index > current && !!m.chord), [sheet, current]);
  const change = (patch: Partial<Concert>) => update({ ...concert, ...patch });

  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    element.focus();
    return () => element.close();
  }, []);

  useEffect(() => {
    try { localStorage.setItem(`song2me-stage:${project}`, JSON.stringify({ tempo, semitones, capo })); }
    catch { setNotice("Ustawienia działają tylko do zamknięcia sceny."); }
  }, [project, tempo, semitones, capo]);

  // Wait for this song's harmony before starting its count-in. Only an
  // actual playing → ended transition may advance the setlist.
  const pendingStart = useRef(concert.autoplay);
  const wasPlaying = useRef(false);
  useEffect(() => {
    const ended = wasPlaying.current && !playing && time >= duration;
    wasPlaying.current = playing;
    if (ended && auto && next && !busy) move(1, true);
    if (pendingStart.current && ready && !busy) {
      pendingStart.current = false;
      if (!playing) toggle();
    }
  }, [playing, time, duration, auto, next, busy, ready, toggle, move]);

  const pedal = useEffectEvent((e: KeyboardEvent) => {
    if (!dialog.current?.open || e.defaultPrevented || e.isComposing || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    if (e.target instanceof HTMLElement) {
      if (e.target.isContentEditable || e.target.closest("input, select, textarea")) return;
      if (e.target.closest(".stage-next") && ["ArrowUp", "ArrowDown", "PageUp", "PageDown"].includes(e.key)) return;
      if (e.target.closest("button") && (e.key === " " || e.key === "Enter")) {
        if (e.repeat) e.preventDefault();
        return;
      }
    }
    const direction = nextKeys.includes(e.key) ? 1 : previousKeys.includes(e.key) ? -1 : 0;
    if (!direction && e.key !== " " && e.key !== "MediaPlayPause") return;
    e.preventDefault();
    e.stopPropagation();
    if (busy || e.repeat || !ready) return;
    if (!direction) toggle();
    else if (direction > 0 ? next : previous) move(direction, playing);
  });

  useEffect(() => {
    // Disabling a focused control during audio preparation can leave focus on body.
    const keydown = (event: KeyboardEvent) => pedal(event);
    window.addEventListener("keydown", keydown, true);
    return () => window.removeEventListener("keydown", keydown, true);
  }, []);

  async function fullscreen() {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    } catch { setNotice("Pełny ekran jest niedostępny. Scena działa w oknie przeglądarki."); }
  }

  return <dialog ref={dialog} className="stage" data-simple={simple} aria-label="Tryb sceniczny"
    onClick={e => {
      // After a tap, return Space to the pedal. Tab users keep native button activation.
      if (e.detail && e.target instanceof Element && e.target.closest("button")) e.currentTarget.focus({ preventScroll: true });
    }}
    onCancel={e => { e.preventDefault(); if (cancel) cancel(); else if (!busy) exit(); }}>
    <header>
      <h2>{position && <small>{position} · </small>}{title}</h2>
      <button aria-pressed={simple} disabled={!!busy} onClick={() => change({ simple: !simple })}>Widok uproszczony</button>
      <IconButton icon={Maximize} label="Pełny ekran" onClick={fullscreen} />
      <IconButton icon={X} label="Wyjdź" hint="Wyjdź ze sceny" disabled={!!busy} onClick={exit} />
    </header>
    {!simple && <div className="stage-options">
      <label>Tempo <select aria-label="Tempo" value={tempo} disabled={playing || !!busy}
        onChange={e => change({ tempo: Number(e.target.value) })}>
        {tempos.map(t => <option key={t} value={t}>{t * 100}%</option>)}</select></label>
      <label>Tonacja <select aria-label="Tonacja" value={semitones} disabled={playing || !!busy}
        onChange={e => change({ semitones: Number(e.target.value) })}>
        {keys.map(n => <option key={n} value={n}>{n > 0 ? "+" : ""}{n}</option>)}</select></label>
      <label>Kapodaster <select aria-label="Kapodaster" value={capo} disabled={!!busy}
        onChange={e => change({ capo: Number(e.target.value) })}>
        {frets.map(n => <option key={n} value={n}>{n || "Brak"}</option>)}</select></label>
      <IconButton icon={Minus} label="Zmniejsz tekst" disabled={size <= 20 || !!busy} onClick={() => change({ size: size - 4 })} />
      <IconButton icon={Plus} label="Powiększ tekst" disabled={size >= 72 || !!busy} onClick={() => change({ size: size + 4 })} />
      <label><input type="checkbox" checked={follow} disabled={!!busy} onChange={e => change({ follow: e.target.checked })} />Przewijanie</label>
      <label><input type="checkbox" checked={count} disabled={!!busy || playing} onChange={e => change({ count: e.target.checked })} />Odliczanie</label>
      {position && <label><input type="checkbox" checked={auto} disabled={!!busy} onChange={e => change({ auto: e.target.checked })} />Automatycznie dalej</label>}
    </div>}
    <div className="stage-cues">
      <span>Teraz <b>{sheet.markers[current]?.chord || "—"}</b></span>
      <span>Następny <b>{sheet.markers[upcoming]?.chord || "—"}</b></span>
      <span>{clock(time)} / {clock(duration)}</span>
    </div>
    <progress aria-label="Przebieg utworu" value={time} max={duration} />
    {(error || notice) && <div role="alert">{error || notice}</div>}
    {busy && <div role="status">{busy} {cancel && <button onClick={cancel}>Anuluj wczytywanie</button>}</div>}
    {!!beats && <strong className="stage-count" aria-label="Pozostałe uderzenia">{beats}</strong>}
    {!ready ? <p>Wczytywanie akordów…</p> : !sheet.cells.length
      ? <p>Brak tekstu i akordów. Dodaj je w panelach „Karaoke” i „Tonacja i akordy”.</p>
      : <FollowSheet sheet={sheet} time={time} current={current} next={upcoming} follow={follow}
          size={size} seek={seek} />}
    <footer>
      {position && <div className="stage-next" aria-live="polite">
        {next ? <>Dalej: <strong tabIndex={0} title={next}>{next}</strong></> : "Ostatni utwór"}
      </div>}
      <div className="stage-transport">
        <IconButton icon={playing ? Pause : Play} label={playing ? "Pauza" : "Graj"} className="primary"
          disabled={!!busy || !ready} onClick={toggle}>{playing ? "Pauza" : "Graj"}</IconButton>
        <IconButton icon={RotateCcw} label="Od początku" disabled={!!busy} onClick={() => seek(0)}>Od początku</IconButton>
        {position && <>
          <IconButton icon={SkipBack} label="Poprzedni" disabled={!previous || !!busy} onClick={() => move(-1, playing)}>Poprzedni</IconButton>
          <IconButton icon={SkipForward} label="Następny" disabled={!next || !!busy} onClick={() => move(1, playing)}>Następny</IconButton>
        </>}
      </div>
      {!simple && <small>Spacja: graj / pauza{position && " · Page Up / Down lub strzałki: utwór"}</small>}
    </footer>
  </dialog>;
}
