import { useCallback, useEffect, useEffectEvent, useRef, useState } from "react";
import { VocalCoach, ScoreHistory } from "./VocalCoach";
import { GuitarCoach } from "./GuitarCoach";
import type { Passage } from "./vocalCoach";
import { exportWav, type Buffers, type Mix } from "./audio";
import { emptySession, intersection, laneClip, readStudio, renderSession, restore, storageKey, type Lane, type Session } from "./multitrack";
import { MultitrackPanel } from "./MultitrackPanel";
import { calibrate, calibration, forgetCalibration, capture, compareTake, takeWav, type Settings, type Take } from "./takes";
import { listTakes, readTake, saveTake, deleteTake, projectWasDeleted, ProjectDeletedError, type TakeKey } from "./takeStorage";
import "./recording.css";
import { Mic, Square, Trash2, X } from "lucide-react";
import { IconButton } from "./IconButton";

type Props = {
  project: string; deleted: boolean; context: AudioContext; buffers: Buffers; mix: Mix;
  onDeleted: (project: string) => void;
  tempo: number; semitones: number; duration: number; loop: boolean;
  close: () => void; download: (blob: Blob, name: string) => void;
  practice: (passage: Passage, take: Settings) => Promise<void>;
};
const labels = { vocals: "Wokal", guitar: "Gitara" };
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

export function RecordingPanel({ project, deleted, onDeleted, context, buffers, mix, tempo, semitones, duration, loop, close, download, practice }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const removed = useRef(false);
  const session = useRef<AbortController | null>(null);
  const stop = useRef<() => void>(() => {});
  const switchTrack = useRef<(original: boolean, gain: number) => void>(() => {});
  const [phase, setPhase] = useState<"idle" | "calibrating" | "preparing" | "recording" | "playing" | "saving" | "mixing">("idle");
  const [measured, setMeasured] = useState(() => calibration(context));
  const [studio, setStudio] = useState(emptySession);
  const studioVersion = useRef<string | null | undefined>(null);
  const pendingStudio = useRef<Session | null>(null);
  const interruptMix = useRef<(() => void) | null>(null);
  const [stale, setStale] = useState(false);
  const [saveFailed, setSaveFailed] = useState(false);
  const [solo, setSolo] = useState<string>();
  const [part, setPart] = useState<Settings["part"]>("vocals");
  const [fragment, setFragment] = useState(loop);
  const [seconds, setSeconds] = useState(0);
  const [recordLength, setRecordLength] = useState(0);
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
  const performance = studio.timeline ? { ...studio.timeline, part } : settings;
  const hasGuitar = !!(buffers.guitar || buffers.b_guitar || buffers.c_guitar);
  const canDiscard = () => !unsaved || window.confirm("Porzucić niezapisane podejście lub zmiany w nagraniu?");
  const canLeaveStudio = () => !pendingStudio.current || window.confirm("Zamknąć panel i porzucić niezapisany montaż?");
  const coach = take && {
    take, savedKey: unsaved ? null : selected, busy, refresh,
    practice: (passage: Passage) => void fileAction(async () => {
      if (!canLeaveStudio()) return;
      await practice(passage, take);
      close();
    }),
  };

  function reset() {
    interruptMix.current = null;
    session.current?.abort();
    session.current = null;
    switchTrack.current = () => {};
    stop.current = () => {};
    setPhase("idle");
    setSolo(undefined);
    setOriginal(false);
  }

  function currentStudio(version = readStudio(project)) {
    if (removed.current || studioVersion.current === undefined) return false;
    if (version === undefined || version === studioVersion.current) return true;
    studioVersion.current = undefined; // Invalidate pending callbacks as well as the controls.
    setStale(true);
    interruptMix.current?.();
    return false;
  }

  const changedStudio = useEffectEvent((event: StorageEvent) => {
    if (event.key !== null && event.key !== storageKey(project)) return;
    const version = readStudio(project);
    currentStudio(version === undefined ? event.newValue : version);
  });

  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    let active = true;
    // Sample before listing takes: a newer session could contain a recording
    // added after the list was read. Never save a filtered copy over it.
    const version = studioVersion.current = readStudio(project) ?? null;
    void listTakes(project).then(keys => {
      if (active) { setSaved(keys); setStudio(restore(project, keys, duration, version)); }
    })
      .catch(() => { if (active) setError("Pamięć lokalna jest niedostępna. Możesz pobrać nagranie WAV."); });
    const hide = () => reset();
    const deviceChanged = () => setMeasured(undefined);
    navigator.mediaDevices?.addEventListener?.("devicechange", deviceChanged);
    window.addEventListener("pagehide", hide);
    window.addEventListener("storage", changedStudio);
    return () => {
      active = false;
      pendingStudio.current = null;
      window.removeEventListener("storage", changedStudio);
      window.removeEventListener("pagehide", hide);
      navigator.mediaDevices?.removeEventListener?.("devicechange", deviceChanged);
      session.current?.abort();
      element.close();
    };
  }, [project, duration]);

  useEffect(() => {
    if (!deleted) return;
    removed.current = true;
    if (phase === "recording") stop.current();
    else if (phase === "idle") {
      if (!unsaved) close();
    } else if (phase !== "saving") reset();
  }, [deleted, phase, unsaved, close]);

  useEffect(() => {
    function warn(e: BeforeUnloadEvent) {
      if (!pendingStudio.current && !unsaved && phase !== "recording") return;
      e.preventDefault(); e.returnValue = true;
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [phase, unsaved]);

  function dismiss() {
    if (phase === "saving" || !canDiscard() || !canLeaveStudio()) return;
    if (phase === "recording" && !window.confirm("Przerwać nagrywanie i porzucić bieżące podejście?")) return;
    reset();
    close();
  }

  async function updateStudio(next: Session) {
    if (!currentStudio()) return;
    if (!next.lanes.length) next = emptySession;
    else if (!next.timeline) next = { ...next, timeline: { start: settings.start, end: settings.end, tempo, semitones } };
    setStudio(next);
    pendingStudio.current = next;
    const key = storageKey(project);
    try {
      // Serialize compare + write across tabs. Keep the UI synchronous so a
      // slider change in the same event as a blur includes the committed cut.
      await navigator.locks.request(key, () => {
        if (pendingStudio.current !== next || removed.current) return;
        const version = readStudio(project);
        if (version === undefined || !currentStudio(version)) { setSaveFailed(true); return; }
        const raw = JSON.stringify(next);
        localStorage.setItem(key, raw);
        studioVersion.current = raw;
        pendingStudio.current = null;
        setSaveFailed(false);
      });
    } catch { if (pendingStudio.current === next) setSaveFailed(true); }
  }

  async function playMix(downloadFile: boolean, lane?: Lane) {
    if ((busy && phase !== "mixing") || !currentStudio()) return;
    const clip = lane && intersection(laneClip(lane), performance);
    if (lane && !clip) return;
    if (phase === "mixing") reset();
    // Audition from the cut itself, leaving mute, timeline and export settings intact.
    const audition = lane ? { ...studio, lanes: [{ ...lane, mute: false }] } : studio;
    const controller = session.current = new AbortController();
    interruptMix.current = reset;
    const { signal } = controller;
    setError(""); setMessage(""); setPhase("preparing");
    try {
      if (!downloadFile) await context.resume();
      if (signal.aborted || !currentStudio()) return;
      const output = await renderSession(buffers, mix, clip ? { ...performance, ...clip } : performance, audition, signal);
      if (signal.aborted || !currentStudio()) return;
      if (downloadFile) {
        const wav = await exportWav(output.buffers, output.mix, true, false, signal);
        if (!signal.aborted && currentStudio()) { download(wav, "Song2Me-wykonanie.wav"); reset(); }
        return;
      }
      const source = context.createBufferSource();
      source.buffer = output.buffers.other;
      source.connect(context.destination);
      source.onended = () => { if (!signal.aborted) reset(); };
      signal.addEventListener("abort", () => { source.onended = null; source.stop(); source.disconnect(); });
      source.start(0, output.mix.start);
      setSolo(lane?.key[1]);
      setPhase("mixing");
    } catch (e) {
      if (!signal.aborted) { reset(); setError(e instanceof Error ? e.message : "Nie udało się przygotować miksu."); }
    }
  }

  async function measureDelay() {
    if (busy) return;
    const controller = session.current = new AbortController();
    setError(""); setMessage(""); setPhase("calibrating");
    try {
      const seconds = await calibrate(context, controller.signal);
      if (!controller.signal.aborted) setMeasured(seconds);
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof DOMException
        ? "Sprawdź dostęp do mikrofonu i wyjście audio."
        : e instanceof Error ? e.message : "Pomiar nie powiódł się.");
    } finally { if (session.current === controller) reset(); }
  }

  async function record(overdub = false) {
    if (busy || (overdub && !currentStudio()) || !canDiscard()) return;
    const controller = session.current = new AbortController();
    if (overdub) interruptMix.current = reset;
    setError(""); setMessage(""); setSeconds(0); setPeak(0); setPhase("preparing");
    try {
      if (await projectWasDeleted(project)) return onDeleted(project);
      controller.signal.throwIfAborted();
      if (overdub && !currentStudio()) return;
      const guide = overdub ? await renderSession(buffers, mix, performance, studio, controller.signal, true) : null;
      controller.signal.throwIfAborted();
      if (overdub && !currentStudio()) return;
      // The guide is already in performance time and pitch. Keep song
      // coordinates on the new take, not the guide's internal preroll.
      const monitor = guide ? { ...settings, tempo: 1, semitones: 0, start: guide.mix.start, end: guide.mix.end } : settings;
      setRecordLength((monitor.end - monitor.start) / monitor.tempo);
      const result = await capture(context, guide?.buffers ?? buffers, guide?.mix ?? mix, monitor, {
        signal: controller.signal,
        started: finish => {
          if (overdub && !currentStudio()) return;
          if (overdub) interruptMix.current = finish; // Keep any microphone samples already recorded.
          stop.current = finish;
          setPhase("recording");
        },
        progress: (elapsed, peak) => { setSeconds(elapsed); setPeak(peak); },
      });
      if (controller.signal.aborted) return;
      setMeasured(calibration(context));
      const names = new Set(saved.map(key => key[2]));
      let number = 1;
      while (names.has(`${labels[part]} ${number}`)) number++;
      setTake({ ...(overdub ? performance : settings), ...result, name: `${labels[part]} ${number}`, shift: 0, gain: 1 });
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
    catch (problem) {
      if (problem instanceof ProjectDeletedError) return onDeleted(project);
      if (!removed.current || deleted) setError("Operacja nie powiodła się. Sprawdź wolne miejsce i dostęp do pamięci przeglądarki.");
    }
    finally { setPhase("idle"); }
  }

  function edit(patch: Partial<Pick<Take, "gain" | "name" | "shift">>) {
    if (!take) return;
    setTake({ ...take, ...patch });
    setMessage(""); setUnsaved(true);
    if (patch.gain !== undefined) switchTrack.current(original, patch.gain);
  }

  function downloadTake(clip: Take, raw = false) {
    return <button disabled={busy} onClick={() => void fileAction(async () => {
      const wav = await takeWav(context, raw ? { ...clip, gain: 1, shift: 0 } : clip);
      download(wav, `${clip.name.trim() || "nagranie"}${raw ? "-surowe" : ""}.wav`);
    })}>{raw ? "Pobierz surowy WAV" : "Pobierz nagranie WAV"}</button>;
  }

  return <dialog ref={dialog} className="recording" aria-labelledby="record-heading"
    onCancel={e => { e.preventDefault(); dismiss(); }}>
    <header><h2 id="record-heading">Nagraj partię</h2>
      <IconButton icon={X} disabled={phase === "saving"} label="Zamknij nagrywanie" onClick={dismiss} /></header>
    <div className="take-content">
    {deleted ? <>
      <p role="alert">Projekt usunięto w innej karcie. Możesz jeszcze pobrać niezapisane podejście jako WAV.</p>
      {unsaved && take && <div className="take-row">
        {(take.gain !== 1 || take.shift !== 0) && downloadTake(take, true)}
        {take.gain > 0 && downloadTake(take)}
      </div>}
      {error && <p>{error}</p>}
    </> : <>
    <p>Załóż słuchawki do nagrania. Mikrofon działa podczas podejścia lub pomiaru opóźnienia. Dźwięk pozostaje na urządzeniu.</p>
    <details className="take-calibration">
      <summary>Opóźnienie mikrofonu · {measured === undefined ? "szacowane" : Math.round(measured * 1000) + " ms"}</summary>
      <p>Zdejmij słuchawki i zbliż jedną z nich do mikrofonu. W ciszy odtworzymy trzy krótkie sygnały.
        Pomiar obejmuje wyjście i wejście audio. Działa dla kolejnych nagrań w tej karcie do odświeżenia.
        Po zmianie sprzętu powtórz pomiar.</p>
      <div className="take-row">
        {phase === "calibrating" ? <>
          <span role="status">Trwa pomiar…</span>
          <button onClick={reset}>Anuluj pomiar</button>
        </> : <button disabled={busy} onClick={measureDelay}>Zmierz opóźnienie</button>}
        {measured !== undefined && <button disabled={busy} onClick={() => {
          forgetCalibration(context);
          setMeasured(undefined);
        }}>Wróć do oszacowania</button>}
      </div>
    </details>
    <div className="take-row">
      <label>Partia <select disabled={busy} value={part} onChange={e => setPart(e.target.value as Settings["part"])}>
        <option value="vocals">Wokal</option><option value="guitar">Gitara</option>
      </select></label>
      <label>Zakres nagrania <select disabled={busy} value={fragment ? "fragment" : "full"} onChange={e => {
        const ab = e.target.value === "fragment";
        setFragment(ab);
        if (studio.lanes.length) updateStudio({ ...studio, timeline: {
          start: ab ? mix.start : 0, end: ab ? mix.end : duration, tempo, semitones,
        } });
      }}>
        <option value="full">Cały utwór</option>
        <option value="fragment" disabled={mix.end - mix.start < 0.05}>A–B · {clock(mix.start)}–{clock(mix.end)}</option>
      </select></label>
      <small>{Math.round(tempo * 100)}% · {semitones > 0 ? "+" : ""}{semitones} półtonów</small>
    </div>
    <p>{part === "guitar" && !hasGuitar ? "Gitara jest częścią podkładu. Aby wyciszyć ją osobno, najpierw wydziel gitarę."
      : `Na czas nagrania wyciszymy partię: ${labels[part]}.`}</p>
    {error && <p role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
    {take && phase !== "recording" && <section>
      <h3>{labels[take.part]} · od {clock(take.start)} · {(take.samples.length / context.sampleRate).toFixed(1)} s</h3>
      <p>Tempo {Math.round(take.tempo * 100)}% · {take.semitones} półtonów · {take.calibrated ? "zmierzona" : "szacowana"} kompensacja {Math.round(take.latency * 1000)} ms</p>
      <div className="take-row">
        {phase !== "playing" && <button className="primary" disabled={busy} onClick={listen}>Odsłuchaj podejście</button>}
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
          const key = await saveTake(project, { ...take, name: take.name.trim() });
          const keys = await listTakes(project);
          if (removed.current) return;
          if (!keys.some(([, id]) => id === key[1])) {
            if (await projectWasDeleted(project)) throw new ProjectDeletedError();
            // A single take can also be removed without deleting its project.
            setSaved(keys);
            setError("Nagranie zniknęło z pamięci urządzenia. Zapisz je ponownie lub pobierz WAV.");
            return;
          }
          setSelected(key); setSaved(keys);
          setUnsaved(false); setMessage("Zapisano na tym urządzeniu.");
        })}>Zapisz podejście</button>
        {downloadTake(take)}
      </div>
      {coach && (take.part === "guitar"
        ? <GuitarCoach key={`${takeVersion}:${take.shift}`} {...coach} project={project} rate={context.sampleRate} />
        : reference && <VocalCoach key={`${takeVersion}:${take.shift}`} {...coach} reference={reference} />)}
    </section>}
    {saved.length > 0 && <section><h3>Zapisane podejścia</h3>
      <p>Dodaj do czterech podejść, aby połączyć je w studiu wielościeżkowym.</p>
      {saved.map(key => <div key={key[1]} className="take-row">
        <button disabled={busy} onClick={() => canDiscard() && void fileAction(async () => {
          const item = await readTake(key);
          if (!item) throw new Error();
          setTake(item); setUnsaved(false); setSelected(key);
          setTakeVersion(n => n + 1);
        })}>{key[2]}</button>
        <button disabled={busy || stale || studio.lanes.length >= 4 || studio.lanes.some(l => l.key[1] === key[1])}
          aria-label={`Dodaj do miksu: ${key[2]}`} onClick={() => void fileAction(async () => {
            const item = await readTake(key);
            if (!item) throw new Error();
            updateStudio({ ...studio, lanes: [...studio.lanes, { key, part: item.part, start: item.start,
              end: item.start + item.samples.length * item.tempo / context.sampleRate,
              gain: item.gain, pan: 0, mute: false, tone: 0, reverb: 0, compress: false }] });
          })}>Dodaj do miksu</button>
        <IconButton icon={Trash2} disabled={busy || stale} label={`Usuń podejście: ${key[2]}`} onClick={() => {
          if (window.confirm(`Usunąć podejście „${key[2]}” z tego urządzenia?`)) void fileAction(async () => {
            if (!currentStudio()) return;
            await deleteTake(key);
            updateStudio({ ...studio, lanes: studio.lanes.filter(l => l.key[1] !== key[1]) });
            if (selected?.[1] === key[1]) {
              setSelected(null);
              if (!unsaved) setTake(null);
            }
            refresh();
            setSaved(await listTakes(project));
          });
        }} />
      </div>)}</section>}
    {stale && <p role="alert">Montaż zmieniono w innej karcie. Zamknij i ponownie otwórz panel nagrywania, aby wczytać aktualny miks.</p>}
    {saveFailed && <div role="alert" className="take-row">
      Nie udało się zapisać montażu. Ostatnie zmiany są dostępne tylko do zamknięcia panelu.
      {!stale && <button disabled={busy} onClick={() => void updateStudio(studio)}>Ponów zapis montażu</button>}
    </div>}
    {!!studio.lanes.length && phase !== "recording" && <MultitrackPanel session={studio} settings={performance}
      differs={performance.start !== settings.start || performance.end !== settings.end ||
        performance.tempo !== tempo || performance.semitones !== semitones}
      busy={busy || stale} playing={phase === "mixing"} hasGuitar={hasGuitar} update={updateStudio}
      solo={solo} preview={lane => playMix(false, lane)} stop={reset} exportMix={() => playMix(true)} record={() => record(true)} />}
    <ScoreHistory project={project} revision={revision} />
    </>}
    </div>
    {!deleted && <footer className="take-controls">
      {phase === "preparing" ? <>
        <span role="status">Przygotowywanie dźwięku…</span>
        <button onClick={reset}>Anuluj</button>
      </> : phase === "recording" ? <>
        <IconButton icon={Square} className="take-record" label="Zakończ nagrywanie"
          disabled={seconds < 0.05} onClick={() => stop.current()}>Zakończ nagrywanie</IconButton>
        <strong>{clock(seconds)}</strong>
        <meter aria-label="Poziom mikrofonu" min={0} max={1} value={peak} />
        <progress aria-label="Postęp nagrania" max={recordLength} value={seconds} />
      </> : phase === "playing" ? <IconButton icon={Square} className="primary" label="Zatrzymaj odsłuch" onClick={reset}>Zatrzymaj odsłuch</IconButton>
        : phase === "mixing" ? <IconButton icon={Square} className="primary" label="Zatrzymaj odtwarzanie miksu" onClick={reset}>Zatrzymaj odtwarzanie miksu</IconButton>
        : <IconButton icon={Mic} className="take-record" label="Rozpocznij nagrywanie" disabled={busy}
            onClick={() => record()}>Rozpocznij nagrywanie</IconButton>}
    </footer>}
  </dialog>;
}
