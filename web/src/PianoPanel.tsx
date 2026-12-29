import { memo, useEffect, useMemo, useRef, useState } from "react";
import { analyze, engrave, type Score, type Note } from "./piano";
import type { Buffers, Mix } from "./audio";
import "./piano.css";

type Props = {
  project: string;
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
  const path = "/api/projects/" + project + "/piano-score";
  const [score, setScore] = useState<Score | null>(null),
    [hand, setHand] = useState(0),
    [index, select] = useState(0);
  const [message, tell] = useState(""),
    [busy, setBusy] = useState(true),
    [dirty, mark] = useState(false);
  const [images, show] = useState<string[]>([]),
    [page, setPage] = useState(0);
  const [fragment, limit] = useState(false),
    [rate, speed] = useState(1),
    [repeat, cycle] = useState(false);
  const [clock, tick] = useState<number | null>(null);
  const running = useRef<AbortController | null>(null),
    player = useRef<AudioContext | null>(null),
    sheet = useRef<HTMLDivElement>(null);
  const saved = useRef(false);
  const lastBar = useRef(0);
  function stop() {
    void player.current?.close();
    player.current = null;
    tick(null);
  }
  useEffect(() => {
    let live = true;
    request(path)
      .then((r) => r.json())
      .then((data) => {
        if (live) {
          saved.current = !!data;
          setScore(data);
          setBusy(false);
        }
      })
      .catch(() => {
        if (live) tell("Nie można wczytać zapisu. Otwórz panel ponownie.");
      });
    return () => {
      live = false;
      running.current?.abort();
      void player.current?.close();
      player.current = null;
    };
  }, [path, request]);
  useEffect(() => {
    if (!visible || playing) stop();
  }, [visible, playing]);
  const layout = useMemo(() => (score ? engrave(score, hand) : null), [score, hand]);
  useEffect(() => {
    if (!layout) return;
    let live = true;
    show([]);
    setPage(0);
    const timer = setTimeout(
      () =>
        void import("./pianoPages")
          .then((m) => m.pages(layout.xml))
          .then((p) => {
            if (live) show(p);
          })
          .catch(() => {
            if (live) tell("Nie udało się wyświetlić partytury.");
          }),
      200,
    );
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [layout]);
  const time = clock ?? position;
  const bar = layout ? layout.starts.filter((t) => t <= time).length : 0;
  useEffect(() => {
    if (!visible || !layout || !score || !sheet.current) return;
    const root = sheet.current;
    root.querySelectorAll(".current,.sounding").forEach((e) => e.classList.remove("current", "sounding"));
    const measure = root.querySelector("#bar" + bar);
    if (!measure && bar && (playing || clock !== null)) {
      const target = images.findIndex((svg) => svg.includes('id="bar' + bar + '"'));
      if (target >= 0) setPage(target);
    }
    if (measure && lastBar.current !== bar && (playing || clock !== null)) {
      lastBar.current = bar;
      const viewport = root.getBoundingClientRect(),
        box = measure.getBoundingClientRect();
      if (box.top < viewport.top || box.bottom > viewport.bottom) root.scrollTop += box.top - viewport.top - 20;
      if (box.left < viewport.left || box.right > viewport.right) root.scrollLeft += box.left - viewport.left - 15;
    }
    measure?.classList.add("current");
    measure?.querySelectorAll(".note").forEach((e) => {
      const i = layout.ids.get(e.id);
      if (i === undefined) return;
      const n = score.notes[i];
      if (n.time <= time && n.time + n.duration > time) e.classList.add("sounding");
    });
  }, [visible, layout, score, bar, time, images, page, playing, clock]);
  function edit(s: Score) {
    stop();
    setScore(s);
    mark(true);
    tell("");
  }
  async function generate() {
    if (
      !audio ||
      ((dirty || saved.current) &&
        !confirm("Zastąpić bieżący szkic i korekty? Zapis w projekcie zmieni się po kliknięciu Zapisz."))
    )
      return;
    const range = fragment
      ? { start: mix.start, end: Math.min(audio.duration, mix.end) }
      : { start: 0, end: audio.duration };
    if (range.end <= range.start) return tell("Ustaw zakres A–B.");
    stop();
    setBusy(true);
    const control = (running.current = new AbortController());
    try {
      const result = await analyze(audio, buffers.drums ?? buffers.b_drums, range, control.signal, tell);
      control.signal.throwIfAborted();
      edit(result);
      select(0);
      setHand(0);
      tell("Sprawdź metrum i podział rąk przed zapisem.");
    } catch (e) {
      tell(control.signal.aborted ? "Anulowano analizę." : String(e));
    } finally {
      running.current = null;
      setBusy(false);
    }
  }
  async function save() {
    if (!score || (saved.current && !confirm("Zastąpić zapisaną partyturę i jej korekty?"))) return;
    setBusy(true);
    try {
      await request(path, {
        method: "PUT",
        headers: { "X-Song2Me-Request": "1", "Content-Type": "application/json" },
        body: JSON.stringify(score),
      });
      saved.current = true;
      mark(false);
      tell("Zapisano partyturę.");
    } catch (e) {
      tell(String(e));
    } finally {
      setBusy(false);
    }
  }
  function listen(original: boolean, looping = false) {
    if (!score || !audio) return;
    stop();
    if (playing && !looping) toggle();
    const from = Math.max(score.start, fragment ? mix.start : 0),
      to = Math.min(score.end, fragment ? mix.end : audio.duration);
    if (to <= from) return tell("Zakres A–B jest poza partyturą.");
    const ctx = (player.current = new AudioContext());
    void ctx.resume();
    const begin = ctx.currentTime + 0.08;
    if (original) {
      const src = ctx.createBufferSource();
      src.buffer = audio;
      src.playbackRate.value = rate;
      src.connect(ctx.destination);
      src.start(begin, from);
      src.stop(begin + (to - from) / rate);
    } else {
      for (const n of score.notes) {
        if ((hand && hand !== n.hand) || n.time >= to || n.time + n.duration <= from) continue;
        const a = begin + Math.max(0, n.time - from) / rate,
          b = begin + (Math.min(to, n.time + n.duration) - from) / rate;
        const o = ctx.createOscillator(),
          g = ctx.createGain();
        o.type = "triangle";
        o.frequency.value = 440 * 2 ** ((n.pitch - 69) / 12);
        g.gain
          .setValueAtTime(0, a)
          .linearRampToValueAtTime(0.105, Math.min(a + 0.008, b))
          .exponentialRampToValueAtTime(0.022, b)
          .linearRampToValueAtTime(0, b + 0.03);
        o.connect(g).connect(ctx.destination);
        o.start(a);
        o.stop(b + 0.04);
      }
    }
    const update = () => {
      if (player.current !== ctx) return;
      const now = from + Math.max(0, ctx.currentTime - begin) * rate;
      if (now >= to) {
        stop();
        if (repeat) listen(original, true);
        return;
      }
      tick(now);
      requestAnimationFrame(update);
    };
    update();
  }
  if (!audio)
    return (
      <section className="karaoke-panel">
        <p>Brak osobnej ścieżki pianina.</p>
        {refine && <button onClick={refine}>Przejdź do wydzielania gitary i pianina</button>}
      </section>
    );
  const n = score?.notes[index];
  function patch(change: Partial<Note>) {
    if (!score || !n) return;
    const note = { ...n, ...change };
    if (
      !Number.isInteger(note.pitch) ||
      note.pitch < 21 ||
      note.pitch > 108 ||
      note.time < score.start ||
      note.duration <= 0 ||
      note.time + note.duration > score.end + 0.00001
    )
      return tell("Sprawdź zakres nuty.");
    edit({ ...score, notes: score.notes.map((v, i) => (i === index ? note : v)) });
  }
  async function midi(s: Score) {
    const { Midi } = await import("@tonejs/midi");
    const file = new Midi();
    file.header.setTempo(s.bpm);
    for (const h of [1, 2]) {
      if (hand && h !== hand) continue;
      const track = file.addTrack();
      track.name = h === 1 ? "Prawa" : "Lewa";
      for (const v of s.notes)
        if (v.hand === h)
          track.addNote({ time: v.time - s.start, duration: v.duration, midi: v.pitch, velocity: 0.75 });
    }
    download(new Blob([new Uint8Array(file.toArray())], { type: "audio/midi" }), "pianino.mid");
  }
  return (
    <section className="karaoke-panel piano-panel">
      <h3>Pianino · {title}</h3>
      <div role="status">
        {message} {dirty && " • Niezapisane zmiany"}
      </div>
      {busy && running.current && <button onClick={() => running.current?.abort()}>Anuluj analizę</button>}
      <fieldset disabled={busy}>
        <div>
          <select
            aria-label="Zakres pianina"
            value={+fragment}
            onChange={(e) => {
              stop();
              limit(!!+e.target.value);
            }}
          >
            <option value="0">Cały utwór</option>
            <option value="1">Fragment A–B</option>
          </select>
          <button onClick={generate}>Generuj nuty na pianino</button>
          {score && (
            <button disabled={!dirty} onClick={save}>
              Zapisz partyturę
            </button>
          )}
        </div>
        {score && layout && (
          <>
            <div>
              <select
                aria-label="Partia"
                value={hand}
                onChange={(e) => {
                  stop();
                  setHand(+e.target.value);
                }}
              >
                <option value="0">Obie ręce</option>
                <option value="1">Prawa ręka</option>
                <option value="2">Lewa ręka</option>
              </select>
              <button onClick={() => listen(false)}>Odtwórz nuty</button>
              <button onClick={() => listen(true)}>Nagranie pianina</button>
              <button disabled={clock === null} onClick={stop}>
                Stop
              </button>
              <select
                aria-label="Tempo ćwiczenia"
                value={rate}
                onChange={(e) => {
                  stop();
                  speed(+e.target.value);
                }}
              >
                {[0.5, 0.75, 0.9, 1, 1.25].map((x) => (
                  <option key={x} value={x}>
                    {x * 100}%
                  </option>
                ))}
              </select>
              <label>
                <input
                  type="checkbox"
                  checked={repeat}
                  onChange={() => {
                    stop();
                    cycle(!repeat);
                  }}
                />{" "}
                Pętla
              </label>
            </div>
            <div>
              <button disabled={!page} onClick={() => setPage(page - 1)}>
                ←
              </button>{" "}
              Strona {page + 1} / {images.length || "…"} · Takt {bar || "–"}
              <button disabled={page + 1 >= images.length} onClick={() => setPage(page + 1)}>
                →
              </button>
              <button
                disabled={!images.length}
                onClick={() => {
                  setBusy(true);
                  void import("./pianoPages")
                    .then((m) => m.pdf(images, score, title))
                    .catch(() => tell("Błąd PDF"))
                    .finally(() => setBusy(false));
                }}
              >
                Pobierz PDF
              </button>
              <button
                onClick={() => download(new Blob([layout.xml], { type: "application/xml" }), "pianino.musicxml")}
              >
                MusicXML
              </button>
              <button onClick={() => midi(score)}>MIDI</button>
            </div>
            <div
              ref={sheet}
              className="piano-paper"
              onClick={(e) => {
                const id = (e.target as Element).closest(".note")?.id;
                const i = id ? layout.ids.get(id) : undefined;
                if (i !== undefined) {
                  select(i);
                  seek(score.notes[i].time);
                  sheet.current?.parentElement?.querySelector("details")?.setAttribute("open", "");
                }
              }}
            >
              {images[page] ? <Sheet svg={images[page]} /> : "Składanie partytury…"}
            </div>
            <details>
              <summary>Korekta rytmu i nut · {score.notes.length} nut</summary>
              <div>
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
                      if (anchor !== score.anchor && anchor >= 0 && anchor < score.end) edit({ ...score, anchor });
                    }}
                  />
                </label>
                <label>
                  Siatka{" "}
                  <select value={score.division} onChange={(e) => edit({ ...score, division: +e.target.value })}>
                    <option value="2">1/8</option>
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
                  <label>
                    Nuta nr{" "}
                    <input
                      type="number"
                      min="1"
                      max={score.notes.length}
                      defaultValue={index + 1}
                      onBlur={(e) => {
                        if (score.notes[+e.target.value - 1]) select(+e.target.value - 1);
                      }}
                    />
                  </label>
                  {(["pitch", "time", "duration"] as const).map((k, i) => (
                    <label key={k}>
                      {["Wysokość MIDI", "Początek (s)", "Długość (s)"][i]}{" "}
                      <input
                        type="number"
                        step={i ? 0.01 : 1}
                        defaultValue={n[k]}
                        onBlur={(e) => {
                          if (e.target.value !== String(n[k])) patch({ [k]: +e.target.value });
                        }}
                      />
                    </label>
                  ))}
                  <select aria-label="Ręka nuty" value={n.hand} onChange={(e) => patch({ hand: +e.target.value })}>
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
          </>
        )}
      </fieldset>
    </section>
  );
}
