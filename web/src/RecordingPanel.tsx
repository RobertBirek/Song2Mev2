import { useCallback, useEffect, useRef, useState } from "react";
import { VocalCoach, ScoreHistory } from "./VocalCoach";
import { GuitarCoach } from "./GuitarCoach";
import type { Passage } from "./vocalCoach";
import type { Buffers, Mix } from "./audio";
import { capture, compareTake, takeWav, type Settings, type Take } from "./takes";
import { listTakes, readTake, saveTake, deleteTake, type TakeKey } from "./takeStorage";
import "./recording.css";

type Props = {
  project: string; context: AudioContext; buffers: Buffers; mix: Mix;
  tempo: number; semitones: number; duration: number; loop: boolean;
  close: () => void; download: (blob: Blob, name: string) => void;
  practice: (passage: Passage, take: Settings) => Promise<void>;
};
const labels = { vocals: "Wokal", guitar: "Gitara" };
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

export function RecordingPanel({ project, context, buffers, mix, tempo, semitones, duration, loop, close, download, practice }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const session = useRef<AbortController | null>(null);
  const stop = useRef<() => void>(() => {});
  const switchTrack = useRef<(original: boolean, gain: number) => void>(() => {});
  const [phase, setPhase] = useState<"idle" | "preparing" | "recording" | "playing" | "saving">("idle");
  const [part, setPart] = useState<Settings["part"]>("vocals");
  const [fragment, setFragment] = useState(loop);
  const [seconds, setSeconds] = useState(0);
  const [peak, setPeak] = useState(0);
  const [take, setTake] = useState<Take | null>(null);
  const [selected, setSelected] = useState<TakeKey | null>(null);
  const [takeVersion, setTakeVersion] = useState(0);
  const [revision, setRevision] = useState(0);
  const refresh = useCallback(() => setRevision(n => n + 1), []);
  const reference = buffers.vocals || buffers.a_vocals || buffers.b_vocals;
  const [unsaved, setUnsaved] = useState(false);
  const [original, setOriginal] = useState(false);
  const [saved, setSaved] = useState<TakeKey[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const busy = phase !== "idle";
  const settings = { part, tempo, semitones, start: fragment ? mix.start : 0, end: fragment ? mix.end : duration };
  const hasGuitar = !!(buffers.guitar || buffers.b_guitar || buffers.c_guitar);
  const canDiscard = () => !unsaved || window.confirm("Porzucić niezapisane podejście lub zmiany w nagraniu?");
  const coach = take && {
    take, savedKey: unsaved ? null : selected, busy, refresh,
    practice: (passage: Passage) => void fileAction(async () => {
      await practice(passage, take);
      close();
    }),
  };

  function reset() {
    session.current?.abort();
    session.current = null;
    switchTrack.current = () => {};
    stop.current = () => {};
    setPhase("idle");
    setOriginal(false);
  }

  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    let active = true;
    void listTakes(project).then(keys => { if (active) setSaved(keys); })
      .catch(() => { if (active) setError("Pamięć lokalna jest niedostępna. Możesz pobrać nagranie WAV."); });
    const hide = () => reset();
    window.addEventListener("pagehide", hide);
    return () => {
      active = false;
      window.removeEventListener("pagehide", hide);
      session.current?.abort();
      element.close();
    };
  }, [project]);

  useEffect(() => {
    if (!unsaved && phase !== "recording") return;
    function warn(e: BeforeUnloadEvent) { e.preventDefault(); e.returnValue = true; }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [phase, unsaved]);

  function dismiss() {
    if (phase === "saving" || !canDiscard()) return;
    if (phase === "recording" && !window.confirm("Przerwać nagrywanie i porzucić bieżące podejście?")) return;
    reset();
    close();
  }

  async function record() {
    if (busy || !canDiscard()) return;
    const controller = session.current = new AbortController();
    setError(""); setMessage(""); setSeconds(0); setPeak(0); setPhase("preparing");
    try {
      const result = await capture(context, buffers, mix, settings, {
        signal: controller.signal,
        started: finish => { stop.current = finish; setPhase("recording"); },
        progress: (elapsed, peak) => { setSeconds(elapsed); setPeak(peak); },
      });
      if (controller.signal.aborted) return;
      const names = new Set(saved.map(key => key[2]));
      let number = 1;
      while (names.has(`${labels[part]} ${number}`)) number++;
      setTake({ ...settings, ...result, name: `${labels[part]} ${number}`, shift: 0, gain: 1 });
      setSelected(null);
      setTakeVersion(n => n + 1);
      setUnsaved(true);
      if (!result.samples.some(v => Math.abs(v) > 0.0001)) setMessage("Nie wykryto sygnału. Sprawdź wejście mikrofonu.");
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof DOMException
        ? (e.name === "NotAllowedError" ? "Zezwól na dostęp do mikrofonu w ustawieniach przeglądarki."
          : "Nie udało się nagrać partii. Sprawdź mikrofon i obsługę AudioWorklet.")
        : e instanceof Error ? e.message : "Sprawdź połączenie mikrofonu.");
    } finally { if (session.current === controller) reset(); }
  }

  async function listen() {
    if (!take || busy) return;
    const controller = session.current = new AbortController();
    setError(""); setPhase("preparing");
    try {
      const update = await compareTake(context, buffers, mix, take, controller.signal, () => {
        if (session.current === controller) reset();
      });
      if (controller.signal.aborted) return;
      switchTrack.current = update;
      setPhase("playing");
    } catch {
      if (!controller.signal.aborted) { reset(); setError("Nie udało się odtworzyć podejścia."); }
    }
  }

  async function fileAction(action: () => Promise<void>) {
    setPhase("saving"); setMessage(""); setError("");
    try { await action(); }
    catch { setError("Operacja nie powiodła się. Sprawdź wolne miejsce i dostęp do pamięci przeglądarki."); }
    finally { setPhase("idle"); }
  }

  function edit(patch: Partial<Pick<Take, "gain" | "name" | "shift">>) {
    if (!take) return;
    setTake({ ...take, ...patch });
    setMessage(""); setUnsaved(true);
    if (patch.gain !== undefined) switchTrack.current(original, patch.gain);
  }

  return <dialog ref={dialog} className="recording" aria-labelledby="record-heading"
    onCancel={e => { e.preventDefault(); dismiss(); }}>
    <header><h2 id="record-heading">Nagraj partię</h2>
      <button disabled={phase === "saving"} aria-label="Zamknij nagrywanie" onClick={dismiss}>×</button></header>
    <p>Załóż słuchawki. Mikrofon nagrywa tylko podczas podejścia. Nagrania pozostają na tym urządzeniu.</p>
    <div className="take-row">
      <label>Partia <select disabled={busy} value={part} onChange={e => setPart(e.target.value as Settings["part"])}>
        <option value="vocals">Wokal</option><option value="guitar">Gitara</option>
      </select></label>
      <label>Zakres nagrania <select disabled={busy} value={fragment ? "fragment" : "full"} onChange={e => setFragment(e.target.value === "fragment")}>
        <option value="full">Cały utwór</option>
        <option value="fragment" disabled={mix.end - mix.start < 0.05}>A–B · {clock(mix.start)}–{clock(mix.end)}</option>
      </select></label>
      <small>{Math.round(tempo * 100)}% · {semitones > 0 ? "+" : ""}{semitones} półtonów</small>
    </div>
    <p>{part === "guitar" && !hasGuitar ? "Gitara jest częścią podkładu. Aby wyciszyć ją osobno, najpierw wydziel gitarę."
      : `Na czas nagrania wyciszymy partię: ${labels[part]}.`}</p>
    {phase === "preparing" ? <div className="take-row"><span role="status">Przygotowywanie dźwięku…</span>
      <button onClick={reset}>Anuluj</button></div> : phase === "recording" ?
      <div className="take-row">
        <button className="take-record" disabled={seconds < 0.05} onClick={() => stop.current()}>Zakończ nagrywanie</button>
        <strong>{clock(seconds)}</strong>
        <meter aria-label="Poziom mikrofonu" min={0} max={1} value={peak} />
        <progress aria-label="Postęp nagrania" max={(settings.end - settings.start) / tempo} value={seconds} />
      </div> : <button className="take-record" disabled={busy} onClick={record}>Rozpocznij nagrywanie</button>}
    {error && <p role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
    {take && phase !== "recording" && <section>
      <h3>{labels[take.part]} · od {clock(take.start)} · {(take.samples.length / context.sampleRate).toFixed(1)} s</h3>
      <p>Tempo {Math.round(take.tempo * 100)}% · {take.semitones} półtonów · szacowana kompensacja {Math.round(take.latency * 1000)} ms</p>
      <div className="take-row">
        {phase === "playing" ? <button className="primary" onClick={reset}>Zatrzymaj odsłuch</button>
          : <button className="primary" disabled={busy} onClick={listen}>Odsłuchaj podejście</button>}
        {[false, true].map(reference => <button key={String(reference)} disabled={phase !== "playing"}
          aria-pressed={original === reference} onClick={() => {
            setOriginal(reference);
            switchTrack.current(reference, take.gain);
          }}>{reference ? "Partia oryginalna" : "Moja partia"}</button>)}
      </div>
      <div className="take-row">
        <label>Głośność nagrania <input type="range" min="0" max="2" step="0.01" value={take.gain}
          disabled={busy && phase !== "playing"} onChange={e => edit({ gain: e.target.valueAsNumber })} /> {Math.round(take.gain * 100)}%</label>
        <label>Korekta nagrania (ms) <input type="number" min="-500" max="500" step="1" disabled={busy} value={take.shift}
          onChange={e => { if (e.target.validity.valid) edit({ shift: e.target.valueAsNumber || 0 }); }} /></label>
      </div>
      <p>Minus przyspiesza partię, plus opóźnia. WAV zawiera sam mikrofon z korektą i głośnością odsłuchu.</p>
      <div className="take-row">
        <label>Nazwa podejścia <input disabled={busy} maxLength={80} value={take.name} onChange={e => edit({ name: e.target.value })} /></label>
        <button disabled={busy || !unsaved || !take.name.trim()} onClick={() => void fileAction(async () => {
          setSelected(await saveTake(project, { ...take, name: take.name.trim() }));
          setSaved(await listTakes(project));
          setUnsaved(false); setMessage("Zapisano na tym urządzeniu.");
        })}>Zapisz podejście</button>
        <button disabled={busy} onClick={() => void fileAction(async () => {
          download(await takeWav(context, take), `${take.name.trim() || "nagranie"}.wav`);
        })}>Pobierz nagranie WAV</button>
      </div>
      {coach && (take.part === "guitar"
        ? <GuitarCoach key={`${takeVersion}:${take.shift}`} {...coach} project={project} rate={context.sampleRate} />
        : reference && <VocalCoach key={`${takeVersion}:${take.shift}`} {...coach} reference={reference} />)}
    </section>}
    {saved.length > 0 && <section><h3>Zapisane podejścia</h3>
      {saved.map(key => <div key={key[1]} className="take-row">
        <button disabled={busy} onClick={() => canDiscard() && void fileAction(async () => {
          const item = await readTake(key);
          if (!item) throw new Error();
          setTake(item); setUnsaved(false); setSelected(key);
          setTakeVersion(n => n + 1);
        })}>{key[2]}</button>
        <button disabled={busy} aria-label={`Usuń podejście: ${key[2]}`} onClick={() => {
          if (window.confirm(`Usunąć podejście „${key[2]}” z tego urządzenia?`)) void fileAction(async () => {
            await deleteTake(key);
            if (selected?.[1] === key[1]) {
              setSelected(null);
              if (!unsaved) setTake(null);
            }
            refresh();
            setSaved(await listTakes(project));
          });
        }}>Usuń</button>
      </div>)}</section>}
    <ScoreHistory project={project} revision={revision} />
  </dialog>;
}
