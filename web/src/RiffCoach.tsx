import { useEffect, useRef, useState } from "react";
import { Trash2, X } from "lucide-react";
import { IconButton } from "./IconButton";
import type { Buffers, Mix } from "./audio";
import type { RiffInstrument, RiffNote } from "./riffs";
import type { Attack } from "./riffCoach.worker";
import { capture, loopPassage } from "./takes";
import { assess, nextTempo, readResults } from "./riffProgress";

type Props = {
  context: AudioContext; buffers: Buffers; mix: Mix; tempo: number; semitones: number;
  instrument: RiffInstrument; notes: RiffNote[]; historyKey: string; close: () => void;
};

function feedback(delta: number, ms: number) {
  const n = Math.abs(delta);
  const unit = n === 1 ? "półton" : n >= 2 && n <= 4 ? "półtony" : "półtonów";
  const pitch = delta ? `${n} ${unit} za ${delta > 0 ? "wysoko" : "nisko"}` : "Trafiona";
  const timing = Math.abs(ms) <= 80 ? "w rytmie" : `${Math.abs(ms)} ms za ${ms > 0 ? "późno" : "wcześnie"}`;
  return `${pitch} · ${timing}`;
}

export function RiffCoach({ context, buffers, mix, tempo: manual, semitones, instrument, notes, historyKey, close }: Props) {
  const [adaptive, setAdaptive] = useState(false);
  const [tempo, setTempo] = useState(manual);
  const dialog = useRef<HTMLDialogElement>(null);
  const session = useRef<AbortController | null>(null);
  const [seconds, setSeconds] = useState<number | null>(null);
  const playback = useRef<AbortController | null>(null);
  const [automatic, setAutomatic] = useState(true);
  const [playing, setPlaying] = useState<number | null>(null);
  const [attempt, setAttempt] = useState<{ id: string; date: number; attacks: Attack[]; tempo: number } | null>(null);
  const [report, setReport] = useState<ReturnType<typeof assess>>([]);
  const [history, setHistory] = useState(() => readResults(historyKey));
  const [storageError, setStorageError] = useState(false);
  const [shift, setShift] = useState(0);
  const [error, setError] = useState("");
  const duration = (mix.end - mix.start) / tempo;

  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    node.focus();
    const hide = () => {
      if (document.hidden) {
        session.current?.abort();
        stopLoop();
      }
    };
    document.addEventListener("visibilitychange", hide);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      session.current?.abort();
      playback.current?.abort();
      node.close();
    };
  }, []);

  function stopLoop() {
    playback.current?.abort();
    playback.current = null;
    setPlaying(null);
  }

  function passage(index: number) {
    const note = notes[index];
    return { start: Math.max(mix.start, note.time - 0.65),
      end: Math.min(mix.end, note.time + note.duration + 0.55) };
  }

  async function playLoop(index: number, rate: number) {
    stopLoop();
    const controller = new AbortController();
    playback.current = controller;
    setPlaying(index);
    try {
      await loopPassage(context, buffers, mix, { ...passage(index), part: instrument, tempo: rate, semitones }, controller.signal);
    } catch {
      if (controller.signal.aborted) return;
      stopLoop();
      setError("Nie udało się odtworzyć pętli.");
    }
  }

  function updateResult(trial: NonNullable<typeof attempt>, correction: number) {
    const tempo = trial.tempo;
    const rows = assess(notes, trial.attacks, mix.start, tempo, semitones, correction);
    setReport(rows);
    const score = { id: trial.id, date: trial.date, tempo, semitones, total: notes.length,
      pitch: rows.filter(row => row?.delta === 0).length,
      rhythm: rows.filter(row => row && Math.abs(row.ms) <= 80).length };
    const results = [score, ...readResults(historyKey).filter(item => item.id !== trial.id)].slice(0, 30);
    if (adaptive) setTempo(nextTempo(tempo, score, trial.attacks.length > 0));
    setHistory(results);
    try {
      localStorage.setItem(historyKey, JSON.stringify(results));
      setStorageError(false);
    } catch { setStorageError(true); }
    return rows;
  }

  async function record() {
    stopLoop();
    const controller = new AbortController();
    session.current = controller;
    const { signal } = controller;
    setSeconds(-1);
    setAttempt(null);
    setError("");
    try {
      const { samples } = await capture(context, buffers, mix, {
        start: mix.start, end: mix.end, part: instrument, tempo, semitones,
      }, { signal, started: () => setSeconds(0), progress: time => setSeconds(time) });
      signal.throwIfAborted();
      setSeconds(duration);
      const worker = new Worker(new URL("./riffCoach.worker.ts", import.meta.url), { type: "module" });
      try {
        const result = await new Promise<Attack[]>((resolve, reject) => {
          signal.addEventListener("abort", () => reject(signal.reason), { once: true });
          worker.onmessage = event => resolve(event.data);
          worker.onerror = () => reject(new Error("Nie udało się rozpoznać nut."));
          worker.postMessage({ samples, rate: context.sampleRate }, [samples.buffer]);
        });
        signal.throwIfAborted();
        const trial = { id: crypto.randomUUID(), date: Date.now(), attacks: result, tempo };
        setAttempt(trial);
        const rows = updateResult(trial, shift);
        const first = rows.findIndex(needsPractice);
        if (automatic && first >= 0 && !document.hidden) void playLoop(first, tempo);
      } finally {
        worker.terminate();
      }
    } catch (problem) {
      setError(signal.aborted ? "Próba przerwana." : problem instanceof DOMException
        ? "Sprawdź dostęp do mikrofonu i spróbuj ponownie."
        : problem instanceof Error ? problem.message : "Nie udało się nagrać próby.");
    } finally {
      session.current = null;
      setSeconds(null);
    }
  }

  function needsPractice(row: typeof report[number]) {
    return !row || row.delta !== 0 || Math.abs(row.ms) > 80;
  }

  return <dialog ref={dialog} className="recording" aria-labelledby="riff-coach-title" onCancel={close}>
    <header><h2 id="riff-coach-title">Trener riffu</h2><IconButton icon={X} label="Zamknij trenera riffu" onClick={close} /></header>
    <p>{instrument === "bass" ? "Bas" : "Gitara"} · {Math.round(tempo * 100)}% · {duration.toFixed(1)} s</p>
    <p>Załóż słuchawki i zagraj pojedyncze nuty od A do B. Wyciszymy Twoją partię.
      Mikrofon działa tylko podczas próby. Nagranie analizujemy lokalnie i nie zapisujemy go.</p>
    <label className="take-row"><input type="checkbox" checked={automatic} disabled={seconds !== null}
      onChange={e => setAutomatic(e.target.checked)} /> Po próbie zapętl pierwszy błąd z podkładem</label>
    <label className="take-row"><input type="checkbox" checked={adaptive} disabled={seconds !== null}
      onChange={e => { setAdaptive(e.target.checked); setTempo(manual); }} /> Dopasuj tempo do wyniku</label>
    {adaptive && <>
      <p>Liczy się słabszy wynik: rytm lub wysokość. Powyżej 90% przyspieszasz, poniżej 70% zwalniasz.</p>
      {attempt && !attempt.attacks.length && <p>Nie wykryto nut. Tempo bez zmian.</p>}
      {seconds === null && <div className="take-row"><strong>Kolejna próba: {Math.round(tempo * 100)}%</strong>
        {attempt && tempo !== attempt.tempo && <button onClick={() => setTempo(attempt.tempo)}>
          Powtórz tempo {Math.round(attempt.tempo * 100)}%</button>}
      </div>}
    </>}
    {seconds === null ? <button className="take-record" onClick={record}>Nagraj próbę</button> : <>
      <p role="status">{seconds < 0 ? "Przygotowanie mikrofonu…" : seconds >= duration ? "Analiza…" : "Nagrywanie…"}</p>
      <progress aria-label="Postęp próby" value={Math.max(0, seconds)} max={duration} />
      <button onClick={() => session.current?.abort()}>Przerwij</button>
    </>}
    {error && <p role="alert">{error}</p>}
    {playing !== null && <div className="take-row">
      <span role="status">Nuta {playing + 1} · {passage(playing).start.toFixed(2)}–{passage(playing).end.toFixed(2)} s</span>
      <button onClick={stopLoop}>Zatrzymaj pętlę</button>
    </div>}
    {attempt && <section>
      <h3>Trafione wysokości: {report.filter(row => row?.delta === 0).length} z {notes.length}</h3>
      <p>Rytm: {report.filter(row => row && Math.abs(row.ms) <= 80).length} z {notes.length} · Tempo próby: {Math.round(attempt.tempo * 100)}%</p>
      <p>Ocena orientacyjna. Szukamy wejść do 250 ms od nuty. Krótkie lub połączone dźwięki mogą pozostać niewykryte.</p>
      <label>Korekta nagrania (ms) <input type="number" min="-500" max="500" value={shift}
        onChange={e => {
          stopLoop();
          const value = Math.max(-500, Math.min(500, Number(e.target.value)));
          setShift(value);
          updateResult(attempt, value);
        }} /></label>
      <ol>{report.map((row, i) => <li key={i}>{notes[i].time.toFixed(2)} s · {row ? feedback(row.delta, row.ms) : "Brak nuty"}{" "}
        {needsPractice(row) && <button aria-pressed={playing === i} aria-label={`Zapętl nutę ${i + 1}`}
          onClick={() => playing === i ? stopLoop() : void playLoop(i, attempt.tempo)}>Zapętl</button>}</li>)}</ol>
    </section>}
    <section>
      <details>
        <summary>Historia prób ({history.length})</summary>
        <p>Ostatnie 30 wyników tego fragmentu i instrumentu w tej przeglądarce. Rytm: wejścia w granicach ±80 ms.</p>
        {history.length ? <>
          <ol>{history.map(row => <li key={row.id}>{new Date(row.date).toLocaleString("pl-PL")} · {Math.round(row.tempo * 100)}%
            {row.semitones !== 0 && ` · transpozycja: ${row.semitones}`} · wysokość {row.pitch}/{row.total} · rytm {row.rhythm}/{row.total}</li>)}</ol>
          <IconButton icon={Trash2} label="Wyczyść historię" onClick={() => {
            try {
              localStorage.removeItem(historyKey);
              setHistory([]);
              setStorageError(false);
            } catch { setStorageError(true); }
          }}>Wyczyść historię</IconButton>
        </> : <p>Brak zapisanych wyników.</p>}
      </details>
      {storageError && <p role="alert">Nie udało się zaktualizować lokalnej historii.</p>}
    </section>
  </dialog>;
}
