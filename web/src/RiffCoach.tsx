import { useEffect, useRef, useState } from "react";
import type { Buffers, Mix } from "./audio";
import type { RiffInstrument, RiffNote } from "./riffs";
import type { Attack } from "./riffCoach.worker";
import { capture } from "./takes";

type Props = {
  context: AudioContext; buffers: Buffers; mix: Mix; tempo: number; semitones: number;
  instrument: RiffInstrument; notes: RiffNote[]; close: () => void;
};

function feedback(delta: number, ms: number) {
  const n = Math.abs(delta);
  const unit = n === 1 ? "półton" : n >= 2 && n <= 4 ? "półtony" : "półtonów";
  const pitch = delta ? `${n} ${unit} za ${delta > 0 ? "wysoko" : "nisko"}` : "Trafiona";
  const timing = Math.abs(ms) <= 80 ? "w rytmie" : `${Math.abs(ms)} ms za ${ms > 0 ? "późno" : "wcześnie"}`;
  return `${pitch} · ${timing}`;
}

export function RiffCoach({ context, buffers, mix, tempo, semitones, instrument, notes, close }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const session = useRef<AbortController | null>(null);
  const [seconds, setSeconds] = useState<number | null>(null);
  const [attacks, setAttacks] = useState<Attack[] | null>(null);
  const [shift, setShift] = useState(0);
  const [error, setError] = useState("");
  const duration = (mix.end - mix.start) / tempo;

  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    const hide = () => { if (document.hidden) session.current?.abort(); };
    document.addEventListener("visibilitychange", hide);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      session.current?.abort();
      node.close();
    };
  }, []);

  async function record() {
    const controller = new AbortController();
    session.current = controller;
    const { signal } = controller;
    setSeconds(-1);
    setAttacks(null);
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
        setAttacks(result);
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

  // Assign each attack to the closest expected onset, at most once, in performance time.
  const targets = notes.map(note => (note.time - mix.start) / tempo);
  const report = notes.map((note, i) => {
    const target = targets[i];
    const left = Math.max(target - 0.25, i ? (target + targets[i - 1]) / 2 : -Infinity);
    const right = Math.min(target + 0.25, i + 1 < notes.length ? (target + targets[i + 1]) / 2 : Infinity);
    const offset = shift / 1000;
    const match = attacks?.filter(a => a.time + offset >= left && a.time + offset < right)
      .sort((a, b) => Math.abs(a.time + offset - target) - Math.abs(b.time + offset - target))[0];
    return match && { delta: match.pitch - note.pitch - semitones, ms: Math.round((match.time + offset - target) * 1000) };
  });

  return <dialog ref={dialog} className="recording" aria-labelledby="riff-coach-title" onCancel={close}>
    <header><h2 id="riff-coach-title">Trener riffu</h2><button onClick={close}>Zamknij</button></header>
    <p>{instrument === "bass" ? "Bas" : "Gitara"} · {Math.round(tempo * 100)}% · {duration.toFixed(1)} s</p>
    <p>Załóż słuchawki i zagraj pojedyncze nuty od A do B. Wyciszymy Twoją partię.
      Mikrofon działa tylko podczas próby. Nagranie analizujemy lokalnie i nie zapisujemy go.</p>
    {seconds === null ? <button className="take-record" onClick={record}>Nagraj próbę</button> : <>
      <p role="status">{seconds < 0 ? "Przygotowanie mikrofonu…" : seconds >= duration ? "Analiza…" : "Nagrywanie…"}</p>
      <progress aria-label="Postęp próby" value={Math.max(0, seconds)} max={duration} />
      <button onClick={() => session.current?.abort()}>Przerwij</button>
    </>}
    {error && <p role="alert">{error}</p>}
    {attacks && <section>
      <h3>Trafione wysokości: {report.filter(row => row?.delta === 0).length} z {notes.length}</h3>
      <p>Ocena orientacyjna. Szukamy wejść do 250 ms od nuty. Krótkie lub połączone dźwięki mogą pozostać niewykryte.</p>
      <label>Korekta nagrania (ms) <input type="number" min="-500" max="500" value={shift}
        onChange={e => setShift(Math.max(-500, Math.min(500, Number(e.target.value))))} /></label>
      <ol>{report.map((row, i) => <li key={i}>{notes[i].time.toFixed(2)} s · {row ? feedback(row.delta, row.ms) : "Brak nuty"}</li>)}</ol>
    </section>}
  </dialog>;
}
