import { lazy, Suspense, memo, useEffect, useMemo, useRef, useState } from "react";
import { makeNote, type Score, type Note, type Variant } from "./piano";
import { pianoSource } from "./InstrumentVersions";
import { usePiano } from "./usePiano";
import { engrave, pianoMidi } from "./pianoNotation";
import { play } from "./pianoAudio";
import { PianoRoll, Keyboard, formatTime, noteLabel } from "./PianoRoll";
import { chordNames } from "./harmony";
import {
  ChevronLeft,
  ChevronRight,
  RotateCcw,
  RotateCw,
  Play,
  Square,
  Music2,
  Piano,
  AudioLines,
  Repeat2,
} from "lucide-react";
import type { Buffers, Mix } from "./audio";
import "./piano.css";

const Practice = lazy(() => import("./PianoPractice").then((m) => ({ default: m.PianoPractice })));

type Props = {
  project: string;
  version?: string;
  title: string;
  buffers: Buffers;
  mix: Mix;
  position: number;
  playing: boolean;
  toggle: () => void;
  visible: boolean;
  refine?(): void;
  seek: (t: number) => void;
  request: (path: string, init?: RequestInit) => Promise<Response>;
  download: (b: Blob, n: string) => void;
};
const Sheet = memo(function Sheet({ svg }: { svg: string }) {
  return <div dangerouslySetInnerHTML={{ __html: svg }} />;
});
export function PianoPanel({
  project,
  version,
  title,
  buffers,
  mix,
  position,
  playing,
  toggle,
  visible,
  refine,
  seek,
  request,
  download,
}: Props) {
  const audio = buffers.piano ?? buffers.b_piano ?? buffers.c_piano;
  const [practice, practiceMode] = useState(false);
  const [hand, setHand] = useState(0),
    [index, select] = useState(0);
  const [images, show] = useState<string[]>([]),
    [page, setPage] = useState(0);
  const [fragment, limit] = useState(false),
    [fast, local] = useState(false);
  const [rate, speed] = useState(1),
    [repeat, cycle] = useState(false),
    [click, metronome] = useState(false),
    [countIn, count] = useState(false);
  const [clock, tick] = useState<number | null>(null),
    [remaining, remainingBeats] = useState(0);
  const [filter, filterFlags] = useState("");
  const [mode, view] = useState("sheet"),
    [snap, snapping] = useState(true),
    [original, recording] = useState(false);
  const [exporting, exportingPdf] = useState(false);
  const player = useRef<AudioContext | null>(null),
    sheet = useRef<HTMLDivElement>(null),
    lastBar = useRef(0);
  const editBox = useRef<HTMLDetailsElement>(null);
  function stop() {
    void player.current?.close();
    player.current = null;
    tick(null);
    remainingBeats(0);
  }
  const piano = usePiano(project, request, audio, buffers.drums ?? buffers.b_drums, () => {
    stop();
    select(0);
    setPage(0);
    filterFlags("");
  }, version);
  const { score, selected, busy, dirty, tell, pending, readOnly } = piano;
  const layout = useMemo(() => (score ? engrave(score, hand) : null), [score, hand]);
  useEffect(
    () => () => {
      void player.current?.close();
    },
    [],
  );
  useEffect(() => {
    if (!visible || playing) {
      stop();
      practiceMode(false);
    }
  }, [visible, playing]);
  useEffect(() => {
    show([]);
    if (!layout) return;
    let renderer: Worker | undefined;
    const timer = setTimeout(() => {
      renderer = new Worker(new URL("./pianoRender.worker.ts", import.meta.url), { type: "module" });
      renderer.onerror = () => {
        tell("Nie udało się uruchomić składu nut.");
        renderer?.terminate();
      };
      renderer.onmessage = ({ data }) => {
        renderer?.terminate();
        if (!data.pages?.length) {
          tell("Nie udało się wyświetlić partytury.");
          return;
        }
        show(data.pages);
        setPage((old) => Math.max(0, Math.min(data.pages.length - 1, old)));
      };
      renderer.postMessage(layout.xml);
    }, 250);
    return () => {
      clearTimeout(timer);
      renderer?.terminate();
    };
  }, [layout, tell]);
  const labels = {
    weak: "Niepewne rozpoznanie",
    removed: "Pominięta nuta",
    span: "Trudny chwyt",
    held: "Skrócone przytrzymanie",
    rhythm: "Przesunięty rytm",
    noise: "Cichy fragment",
  };
  const flags = useMemo(
    () => (score?.flags ?? []).filter((f) => !filter || f.reason === filter),
    [score, filter],
  );
  const flagOptions = useMemo(
    () =>
      flags.map((f, i) => (
        <option key={i} value={i}>
          {formatTime(f.time)},{Math.floor(f.time * 10) % 10} · {noteLabel(f.pitch)} · {labels[f.reason]}
        </option>
      )),
    [flags],
  );
  function checkFlag(i: number) {
    const f = flags[i];
    if (!f || !score) return;
    move(f.time);
    const idx = score.notes.findIndex((n) => Math.abs(n.time - f.time) < 0.01 && n.pitch === f.pitch);
    if (idx >= 0) select(idx);
  }
  const time = clock ?? position;
  function pause() {
    if (clock !== null) seek(clock);
    stop();
  }
  const bar = layout ? Math.max(1, layout.starts.filter((t) => t <= time).length) : 0;
  useEffect(() => {
    if (!visible || !layout || !score || !sheet.current) return;
    const root = sheet.current;
    root
      .querySelectorAll(".current,.sounding,.picked")
      .forEach((e) => e.classList.remove("current", "sounding", "hand1", "hand2", "picked"));
    const measure = root.querySelector("#bar" + bar);
    if (!measure && bar && (playing || clock !== null)) {
      const target = images.findIndex((svg) => svg.includes('id="bar' + bar + '"'));
      if (target >= 0) setPage(target);
    }
    if (measure && lastBar.current !== bar && (playing || clock !== null)) {
      lastBar.current = bar;
      const viewport = root.getBoundingClientRect(),
        box = measure.getBoundingClientRect();
      if (box.top < viewport.top || box.bottom > viewport.bottom)
        root.scrollTop += box.top - viewport.top - 20;
      if (box.left < viewport.left || box.right > viewport.right)
        root.scrollLeft += box.left - viewport.left - 15;
    }
    measure?.classList.add("current");
    root.querySelectorAll(".note").forEach((e) => {
      const i = layout.ids.get(e.id);
      if (i === undefined) return;
      const n = score.notes[i];
      if (i === index) e.classList.add("picked");
      if (n.time <= time && n.time + n.duration > time && e.closest(".measure") === measure)
        e.classList.add("sounding", "hand" + n.hand);
    });
  }, [visible, layout, score, bar, time, images, page, playing, clock, index, mode]);
  if (!audio)
    return (
      <section className="karaoke-panel">
        <p>Brak osobnej ścieżki pianina.</p>
        {refine && <button onClick={refine}>Przejdź do wydzielania gitary i pianina</button>}
      </section>
    );
  const range = fragment
    ? { start: mix.start, end: Math.min(audio.duration, mix.end) }
    : { start: 0, end: audio.duration };
  const from = Math.max(score?.start ?? 0, range.start),
    to = Math.min(score?.end ?? audio.duration, range.end);
  const isFragment = !!score && (score.start > 0 || score.end < audio.duration - 0.01);
  const target = piano.available.find(
    (j) => j.start === 0 && j.end >= audio.duration - 0.01 && j.id !== selected.id,
  );
  async function listen(source: boolean, start = time) {
    if (!audio || !score) return;
    stop();
    if (playing) toggle();
    if (to <= from) return tell("Zakres A–B jest poza partyturą.");
    recording(source);
    const ctx = (player.current = new AudioContext());
    tick(start >= from && start < to ? start : from);
    try {
      await ctx.resume();
      await play(
        ctx,
        {
          score,
          hand,
          original: source ? audio : undefined,
          rate,
          from,
          to,
          start,
          loop: repeat,
          click,
          countIn: countIn && clock === null,
        },
        (at, beats) => {
          if (player.current === ctx) {
            tick(at);
            remainingBeats(beats);
          }
        },
        () => {
          if (player.current === ctx) stop();
        },
      );
    } catch (e) {
      if (player.current === ctx) {
        stop();
        tell(String(e));
      }
    }
  }
  function move(t: number) {
    stop();
    seek(t);
    if (layout) {
      const number = layout.starts.filter((at) => at <= t).length;
      const target = images.findIndex((svg) => svg.includes('id="bar' + number + '"'));
      if (target >= 0) setPage(target);
    }
  }
  function pick(i: number) {
    if (!score?.notes[i]) return;
    select(i);
    move(score.notes[i].time);
  }
  function edit(s: Score) {
    if (readOnly || !score) return;
    stop();
    if (
      score.division !== s.division ||
      score.anchor !== s.anchor ||
      score.bpm !== s.bpm ||
      s.changes !== score.changes
    )
      s.written = false;
    piano.edit(s);
  }
  function patch(change: Partial<Note>, i = index) {
    if (!score || !score.notes[i]) return;
    const next = { ...score.notes[i], ...change };
    if (
      !Number.isInteger(next.pitch) ||
      next.pitch < 21 ||
      next.pitch > 108 ||
      !Number.isInteger(next.velocity) ||
      next.velocity < 1 ||
      next.velocity > 127 ||
      next.time < score.start ||
      next.duration <= 0 ||
      next.time + next.duration > score.end + 0.00001
    )
      return tell("Sprawdź zakres nuty.");
    edit({ ...score, notes: score.notes.map((v, j) => (j === i ? next : v)) });
  }
  function add(t: number, pitch: number) {
    if (!score || score.notes.length >= 20000 || readOnly || pitch < 21 || pitch > 108) return;
    const time = t >= score.start && t < score.end ? t : score.start;
    const n = makeNote(
      { pitch, time, duration: Math.min(score.end - time, 30 / score.bpm), velocity: 84, confidence: 1 },
      crypto.randomUUID(),
      hand || (pitch < 60 ? 2 : 1),
    );
    edit({ ...score, notes: [...score.notes, n] });
    select(score.notes.length);
    seek(time);
  }
  const n = score?.notes[index];
  const names = { faithful: "Wierna", medium: "Średniozaawansowana", easy: "Łatwa" };
  const filename = selected.id ? "pianino-" + selected.variant : "pianino";
  const activeTitle = selected.id ? names[selected.variant] : "Archiwum";
  const changeVariant = (v: Variant) => void piano.open(selected.id, v);
  const disabled = busy || exporting;
  return (
    <section className="piano-panel">
      <header className="piano-heading">
        <div>
          <small>
            <Piano size={16} /> PIANINO 2.0 {version && " · Źródło analizy · " + pianoSource(version)}
          </small>
          <h3>{title}</h3>
        </div>
        {score && (
          <div className="piano-signature">
            <b>
              {score.key || "—"}
              {score.key && score.uncertain ? " ?" : ""}
            </b>
            <b>{score.beats}/4</b>
            <b>♩ {Math.round(score.bpm * 10) / 10}</b>
          </div>
        )}
      </header>
      <div role="status">
        {piano.message}
        {dirty && " • Niezapisane zmiany"}
      </div>
      {piano.conflict && (
        <button onClick={() => piano.open(selected.id, selected.variant)}>Wczytaj bieżącą wersję</button>
      )}
      {pending && (
        <div className="piano-row">
          <progress max={100} value={pending.progress} />
          {pending.cancel
            ? "Anulowanie…"
            : pending.status === "queued"
              ? "W kolejce"
              : "Analiza pianina · " + pending.progress + "%"}
        </div>
      )}
      {(pending || piano.running) && (
        <button disabled={!!pending?.cancel} onClick={piano.cancel}>
          Anuluj analizę
        </button>
      )}
      <fieldset disabled={disabled}>
        <div className="piano-row source-row">
          <select
            aria-label="Zakres pianina"
            value={+fragment}
            onChange={(e) => {
              pause();
              limit(!!+e.target.value);
            }}
          >
            <option value="0">Cały utwór</option>
            <option value="1">
              Fragment A–B · {formatTime(mix.start)}–{formatTime(mix.end)}
            </option>
          </select>
          <select aria-label="Silnik analizy" value={+fast} onChange={(e) => local(!!+e.target.value)}>
            <option value="0">Dokładna · VPS</option>
            <option value="1">Szybka · przeglądarka</option>
          </select>
          <button
            className={score ? "" : "primary"}
            disabled={!!pending}
            onClick={() => piano.generate(range, fast)}
          >
            {score ? "Nowa analiza" : "Generuj nuty na pianino"}
          </button>
          {!!piano.ready && (
            <button onClick={() => piano.materialize(piano.ready!, piano.ready)}>Otwórz wynik analizy</button>
          )}
          {!score && !pending && !busy && <small>Powstanie wersja wierna i uproszczona na dwie ręce.</small>}
        </div>
        {score && layout && (
          <>
            <div className="piano-row versions">
              <button
                className="icon-button practice-open"
                onClick={() => {
                  stop();
                  if (playing) toggle();
                  practiceMode(true);
                }}
              >
                <Piano size={17} />
                Ćwicz
              </button>
              {piano.available.length > 0 && (
                <>
                  <select
                    aria-label="Zapisana analiza"
                    value={selected.id}
                    onChange={(e) => piano.open(e.target.value)}
                  >
                    {piano.available.map((j, i) => (
                      <option key={j.id} value={j.id}>
                        {j.start || j.end < audio.duration - 0.01
                          ? "A–B " + formatTime(j.start) + "–" + formatTime(j.end)
                          : "Całość"}{" "}
                        · {j.version && pianoSource(j.version) + " · "}{j.engine === "crnn" ? "VPS" : "Szybka"} · {piano.available.length - i}
                      </option>
                    ))}
                    {piano.legacy && <option value="">Archiwum · pierwotne nuty</option>}
                  </select>
                  {selected.id && (
                    <>
                      <div className="piano-tabs">
                        <button
                          aria-pressed={selected.variant === "faithful"}
                          onClick={() => changeVariant("faithful")}
                        >
                          Wierna
                        </button>
                        <button
                          aria-pressed={selected.variant !== "faithful"}
                          onClick={() => changeVariant("medium")}
                        >
                          Uproszczona
                        </button>
                      </div>
                      {selected.variant !== "faithful" && (
                        <select
                          aria-label="Poziom trudności"
                          value={selected.variant}
                          onChange={(e) => changeVariant(e.target.value as Variant)}
                        >
                          <option value="medium">{names.medium}</option>
                          <option value="easy">{names.easy}</option>
                        </select>
                      )}
                      {piano.alternatives.length > 1 && (
                        <select
                          aria-label="Historia poprawek"
                          value={selected.revision}
                          onChange={(e) => piano.open(selected.id, selected.variant, +e.target.value)}
                        >
                          {piano.alternatives.map((r) => (
                            <option key={r.revision} value={r.revision}>
                              Wersja {r.revision} · {r.created} UTC
                            </option>
                          ))}
                        </select>
                      )}
                    </>
                  )}
                </>
              )}
              {readOnly ? (
                <small>Oryginalny zapis · tylko do odczytu</small>
              ) : (
                <>
                  <button
                    className="icon-button"
                    disabled={!piano.canUndo}
                    aria-label="Cofnij"
                    onClick={() => {
                      stop();
                      piano.undo();
                      select(0);
                    }}
                  >
                    <RotateCcw size={16} />
                  </button>
                  <button
                    className="icon-button"
                    disabled={!piano.canRedo}
                    aria-label="Ponów"
                    onClick={() => {
                      stop();
                      piano.redo();
                      select(0);
                    }}
                  >
                    <RotateCw size={16} />
                  </button>
                  <button
                    className="primary"
                    disabled={!dirty && selected.revision === piano.latest}
                    onClick={piano.save}
                  >
                    {selected.revision < piano.latest ? "Przywróć jako nową wersję" : "Zapisz partyturę"}
                  </button>
                </>
              )}
            </div>
            {isFragment && target && selected.id && (
              <button
                disabled={dirty}
                onClick={() => piano.applyFragment({ id: target.id, variant: selected.variant, revision: 0 })}
              >
                Wstaw A–B do najnowszej pełnej partytury
              </button>
            )}
            {practice && visible && (
              <Suspense fallback={<div>Otwieram ćwiczenie…</div>}>
                <Practice
                  score={score}
                  title={title}
                  version={activeTitle}
                  storage={`piano-practice:${project}:${selected.id}:${selected.variant}`}
                  bars={hand === 0 ? layout : null}
                  download={download}
                  close={() => practiceMode(false)}
                />
              </Suspense>
            )}
            <div className="piano-deck">
              <div className="piano-row">
                <button
                  className="icon-button"
                  aria-pressed={clock !== null && !original}
                  onClick={() => listen(false)}
                >
                  <Play size={15} /> Odtwórz nuty
                </button>
                <button
                  className="icon-button"
                  aria-pressed={clock !== null && original}
                  onClick={() => listen(true)}
                >
                  <AudioLines size={17} /> Nagranie pianina
                </button>
                <button className="icon-button" disabled={clock === null} onClick={pause}>
                  <Square size={13} /> Stop
                </button>
                <select
                  aria-label="Partia"
                  value={hand}
                  onChange={(e) => {
                    pause();
                    setHand(+e.target.value);
                  }}
                >
                  <option value="0">Obie ręce</option>
                  <option value="1">Prawa ręka</option>
                  <option value="2">Lewa ręka</option>
                </select>
                <select
                  aria-label="Tempo ćwiczenia"
                  value={rate}
                  onChange={(e) => {
                    pause();
                    speed(+e.target.value);
                  }}
                >
                  {[0.5, 0.6, 0.7, 0.75, 0.8, 0.9, 1, 1.1, 1.25].map((x) => (
                    <option key={x} value={x}>
                      {Math.round(x * 100)}%
                    </option>
                  ))}
                </select>
                <button
                  className="icon-button"
                  aria-pressed={repeat}
                  onClick={() => {
                    pause();
                    cycle(!repeat);
                  }}
                >
                  <Repeat2 size={16} /> Pętla
                </button>
                <label>
                  <input
                    type="checkbox"
                    checked={click}
                    onChange={() => {
                      pause();
                      metronome(!click);
                    }}
                  />{" "}
                  Metronom
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={countIn}
                    onChange={() => {
                      pause();
                      count(!countIn);
                    }}
                  />{" "}
                  Odliczanie
                </label>
              </div>
              <div className="piano-row piano-line">
                <output>
                  {remaining ? "Odliczanie " + remaining : formatTime(Math.max(from, Math.min(time, to)))}
                </output>
                <input
                  type="range"
                  min={from}
                  max={Math.max(from, to)}
                  step=".01"
                  aria-label="Pozycja pianina"
                  value={Math.max(from, Math.min(time, to))}
                  onChange={(e) => move(+e.target.value)}
                />
                <span>{formatTime(to)}</span>
                <span className="left-hand">● Lewa</span>
                <span className="right-hand">● Prawa</span>
              </div>
              <Keyboard score={score} time={time} hand={hand} index={index} onSelect={pick} />
            </div>
            <div className="piano-row">
              <div className="piano-tabs">
                <button className="icon-button" aria-pressed={mode === "sheet"} onClick={() => view("sheet")}>
                  <Music2 size={16} /> Partytura
                </button>
                <button aria-pressed={mode === "roll"} onClick={() => view("roll")}>
                  Piano Roll
                </button>
              </div>
              {mode === "sheet" && (
                <>
                  <button
                    className="icon-button"
                    aria-label="Poprzednia strona"
                    disabled={!page}
                    onClick={() => setPage(page - 1)}
                  >
                    <ChevronLeft size={17} />
                  </button>
                  <span>
                    {images.length ? page + 1 : 0} / {images.length} · Takt {bar || "–"}
                  </span>
                  <button
                    className="icon-button"
                    aria-label="Następna strona"
                    disabled={page + 1 >= images.length}
                    onClick={() => setPage(page + 1)}
                  >
                    <ChevronRight size={17} />
                  </button>
                </>
              )}
              <div className="piano-tabs exports">
                <button
                  disabled={!images.length}
                  onClick={async () => {
                    exportingPdf(true);
                    try {
                      await (
                        await import("./pianoPages")
                      ).pdf(images, score, title + " · " + activeTitle, filename);
                    } catch {
                      tell("Błąd PDF");
                    } finally {
                      exportingPdf(false);
                    }
                  }}
                >
                  PDF
                </button>
                <button
                  onClick={() =>
                    download(new Blob([layout.xml], { type: "application/xml" }), filename + ".musicxml")
                  }
                >
                  MusicXML
                </button>
                <button
                  onClick={async () => {
                    try {
                      download(await pianoMidi(score, hand), filename + ".mid");
                    } catch {
                      tell("Błąd MIDI");
                    }
                  }}
                >
                  MIDI
                </button>
              </div>
            </div>
            {mode === "sheet" ? (
              <div
                ref={sheet}
                className="piano-paper"
                onClick={(e) => {
                  const id = (e.target as Element).closest(".note")?.id;
                  const i = id ? layout.ids.get(id) : undefined;
                  if (i !== undefined) {
                    pick(i);
                    if (editBox.current) editBox.current.open = true;
                  }
                }}
              >
                {images[page] ? <Sheet svg={images[page]} /> : "Składanie partytury…"}
              </div>
            ) : (
              <PianoRoll
                score={score}
                time={time}
                playing={playing || clock !== null}
                index={index}
                hand={hand}
                snap={snap}
                readOnly={readOnly}
                select={pick}
                setPosition={move}
                add={add}
                patch={patch}
              />
            )}
            {!readOnly && (
              <details ref={editBox} open={mode === "roll" || undefined}>
                <summary>Korekta rytmu i nut · {score.notes.length} nut</summary>
                <div className="piano-row">
                  <label>
                    Tonacja{" "}
                    <select
                      value={score.key}
                      onChange={(e) => edit({ ...score, key: e.target.value, uncertain: false })}
                    >
                      <option value="">Bez znaków</option>
                      {chordNames.map((k) => (
                        <option key={k}>{k}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={score.chords}
                      onChange={(e) => edit({ ...score, chords: e.target.checked })}
                    />{" "}
                    Symbole akordów
                  </label>
                  <label>
                    <input type="checkbox" checked={snap} onChange={(e) => snapping(e.target.checked)} />{" "}
                    Przyciągaj do siatki
                  </label>
                  <button onClick={() => add(time, n?.pitch ?? 60)}>Dodaj nutę</button>
                </div>
                <div className="piano-row">
                  <label>
                    BPM{" "}
                    <input
                      type="number"
                      key={score.bpm}
                      defaultValue={score.bpm}
                      onBlur={(e) => {
                        const bpm = +e.target.value;
                        if (bpm !== score.bpm && bpm >= 30 && bpm <= 300) edit({ ...score, bpm });
                      }}
                    />
                  </label>
                  <label>
                    Metrum{" "}
                    <select value={score.beats} onChange={(e) => edit({ ...score, beats: +e.target.value })}>
                      {[2, 3, 4].map((b) => (
                        <option key={b} value={b}>
                          {b}/4
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Początek taktu (s){" "}
                    <input
                      type="number"
                      step=".01"
                      key={score.anchor}
                      defaultValue={score.anchor}
                      onBlur={(e) => {
                        const anchor = +e.target.value;
                        if (anchor !== score.anchor && anchor >= 0 && anchor < score.end)
                          edit({ ...score, anchor });
                      }}
                    />
                  </label>
                  <label>
                    Siatka{" "}
                    <select
                      value={score.division}
                      onChange={(e) => edit({ ...score, division: +e.target.value })}
                    >
                      <option value="2">1/8</option>
                      <option value="3">Triole</option>
                      <option value="4">1/16</option>
                    </select>
                  </label>
                  {!!score.changes.length && (
                    <button onClick={() => edit({ ...score, changes: [] })}>
                      Użyj stałego tempa ({score.changes.length} zmian)
                    </button>
                  )}
                </div>
                {n && (
                  <div key={JSON.stringify(n)}>
                    <b>{noteLabel(n.pitch)}</b>
                    <small>
                      W nagraniu · {n.originalTime.toFixed(2)} s · {n.originalDuration.toFixed(2)} s
                    </small>
                    <label>
                      Nuta nr{" "}
                      <input
                        type="number"
                        min="1"
                        max={score.notes.length}
                        defaultValue={index + 1}
                        onBlur={(e) => {
                          if (score.notes[+e.target.value - 1]) pick(+e.target.value - 1);
                        }}
                      />
                    </label>
                    {(["pitch", "time", "duration", "velocity"] as const).map((k, i) => (
                      <label key={k}>
                        {["Wysokość MIDI", "Początek (s)", "Długość (s)", "Dynamika"][i]}{" "}
                        <input
                          type="number"
                          step={i === 1 || i === 2 ? 0.01 : 1}
                          defaultValue={n[k]}
                          onBlur={(e) => {
                            if (e.target.value !== String(n[k])) patch({ [k]: +e.target.value });
                          }}
                        />
                      </label>
                    ))}
                    <select
                      aria-label="Ręka nuty"
                      value={n.hand}
                      onChange={(e) => patch({ hand: +e.target.value })}
                    >
                      <option value="1">Prawa</option>
                      <option value="2">Lewa</option>
                    </select>
                    <button
                      disabled={score.notes.length === 1}
                      onClick={() => {
                        edit({ ...score, notes: score.notes.filter((_, i) => i !== index) });
                        select(Math.max(0, index - 1));
                      }}
                    >
                      Usuń nutę
                    </button>
                  </div>
                )}
              </details>
            )}
            {!!score.flags.length && (
              <div className="piano-row">
                <label>
                  Do sprawdzenia · {flags.length}
                  <select
                    aria-label="Rodzaj korekty"
                    value={filter}
                    onChange={(e) => filterFlags(e.target.value)}
                  >
                    <option value="">Wszystkie miejsca</option>
                    {Object.entries(labels).map(
                      ([v, label]) =>
                        score.flags.some((f) => f.reason === v) && (
                          <option key={v} value={v}>
                            {label}
                          </option>
                        ),
                    )}
                  </select>
                </label>
                <select
                  aria-label="Miejsca do sprawdzenia"
                  value=""
                  onChange={(e) => {
                    if (e.target.value !== "") checkFlag(+e.target.value);
                  }}
                >
                  <option value="">Przejdź do miejsca…</option>
                  {flagOptions}
                </select>
                <button
                  onClick={() =>
                    checkFlag(
                      Math.max(
                        0,
                        flags.findIndex((f) => f.time > time + 0.025),
                      ),
                    )
                  }
                >
                  Następne miejsce
                </button>
              </div>
            )}
            <small>
              Fortepian Salamander · Alexander Holm ·{" "}
              <a href="/piano/LICENSE.txt" target="_blank" rel="noreferrer">
                Autorzy i licencje
              </a>
            </small>
          </>
        )}
      </fieldset>
    </section>
  );
}
