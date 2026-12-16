import { memo, useEffect, useRef, useState } from "react";
import type { Take } from "./takes";
import { listScores, saveScore, type TakeKey } from "./takeStorage";
import { coachInput, hop, type Passage, type Progress, type Report } from "./vocalCoach";
import "./vocalCoach.css";

type Props = {
  reference: AudioBuffer; take: Take; savedKey: TakeKey | null; busy: boolean;
  practice: (passage: Passage) => void; refresh: () => void;
};

function stamp(seconds: number) {
  const tenths = Math.round(seconds * 10);
  return `${Math.floor(tenths / 600)}:${String(Math.floor(tenths / 10) % 60).padStart(2, "0")},${tenths % 10}`;
}

const Melody = memo(function Melody({ report, start, tempo }: { report: Report; start: number; tempo: number }) {
  const notes = [...report.target, ...report.sung].filter(Boolean);
  const bottom = Math.floor(notes.reduce((a,b) => Math.min(a,b))) - 1;
  const top = Math.ceil(notes.reduce((a,b) => Math.max(a,b))) + 1;
  const width = Math.max(480, Math.round(report.target.length * hop * 32));
  const x = (i: number) => 12 + i / report.target.length * (width - 24);
  const y = (pitch: number) => 144 - (pitch - bottom) / (top - bottom) * 132;
  function path(track: number[]) {
    return track.map((note, i) => note ?
      `${track[i - 1] ? "L" : "M"}${x(i).toFixed(1)} ${y(note).toFixed(1)}` : "").join("");
  }
  return <div className="melody" tabIndex={0}>
    <svg role="img" aria-label="Melodia oryginału i nagrania" width={width} height="174">
      {Array.from({ length: Math.floor((width - 24) / 110) }, (_, i) => {
        const index = i * 110 / (width - 24) * report.target.length;
        return <g key={i}>
          <path d={`M${x(index)} 8v142`} stroke="#30394a" />
          <text x={x(index)} y="166" fill="currentColor">{stamp(start + index * hop * tempo)}</text>
        </g>;
      })}
      <path d={path(report.target)} stroke="#70d1bd" strokeWidth="5" fill="none" />
      <path d={path(report.sung)} stroke="#eeaa7d" strokeWidth="2" fill="none" />
    </svg>
  </div>;
});

export function VocalCoach({ reference, take, savedKey, busy, practice, refresh }: Props) {
  const worker = useRef<Worker | null>(null);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<Report | null>();
  const [error, setError] = useState("");

  useEffect(() => () => worker.current?.terminate(), []);
  useEffect(() => {
    if (!result || !savedKey) return;
    const { pitch, timing, coverage } = result;
    void saveScore(savedKey, {
      id: savedKey[1], name: savedKey[2], date: Date.now(), pitch, timing, coverage,
      start: take.start, end: take.start + take.samples.length * take.tempo / reference.sampleRate,
      tempo: take.tempo, semitones: take.semitones,
    }).then(refresh).catch(() => setError("Nie udało się zapisać wyniku na tym urządzeniu."));
  }, [result, savedKey, refresh, reference.sampleRate, take.start, take.samples.length, take.tempo, take.semitones]);

  function stop() {
    worker.current?.terminate();
    worker.current = null;
    setRunning(false);
  }
  function fail() {
    stop();
    setError("Nie udało się przeanalizować nagrania. Spróbuj ponownie.");
  }
  function analyze() {
    setError("");
    setRunning(true);
    setResult(undefined);
    try {
      const input = coachInput(reference, take);
      const job = new Worker(new URL("./vocalCoach.worker.ts", import.meta.url), { type: "module" });
      worker.current = job;
      job.onmessage = ({ data }: MessageEvent<Report | null>) => {
        if (worker.current !== job) return;
        stop();
        setResult(data);
      };
      job.onerror = fail;
      job.postMessage(input, [input.voice.buffer, input.reference.buffer]);
    } catch { fail(); }
  }

  return <section className="coach">
    <div className="take-row">
      <h3>Nauczyciel śpiewu</h3>
      {running ? <button onClick={stop}>Anuluj analizę</button> :
        <button disabled={busy} onClick={analyze}>Oceń śpiew</button>}
    </div>
    {running && <p role="status">Porównuję Twój głos z wokalem oryginalnym…</p>}
    {error && <p role="alert">{error}</p>}
    {result === null && <p role="status">Za mało wspólnego śpiewu, by ocenić wykonanie. Sprawdź sygnał mikrofonu i synchronizację.</p>}
    {result && <div role="region" aria-label="Wynik śpiewu">
      <div className="coach-scores">
        <div>Intonacja<strong aria-label="Intonacja">{result.pitch}%</strong></div>
        <div>Rytm wejść<strong aria-label="Rytm wejść">{result.timing === null ? "—" : `${result.timing}%`}</strong></div>
        <div>Pokrycie<strong aria-label="Pokrycie">{result.coverage}%</strong></div>
      </div>
      <p>Intonacja: odsetek trafień w granicach ±50 centów tam, gdzie słychać oba głosy. Pokrycie: część melodii, w której słychać Twój głos.
        {result.entries ? ` Wejścia po pauzie: ${result.entries} (tolerancja ±120 ms).` : " Brak wyraźnych wejść po pauzie."}</p>
      <div className="coach-legend"><span>Oryginał</span><span>Twój głos</span></div>
      <Melody report={result} start={take.start} tempo={take.tempo} />
      <p>Wyżej na wykresie oznacza wyższy dźwięk. Czasy dotyczą utworu. Chórki i przesłuchy mogą zniekształcić wynik.</p>
      {!savedKey && <p>Zapisz podejście, aby zachować wynik i ćwiczyć w pętli.</p>}
      {result.passages.map(p => <div key={p.start} className="coach-passage">
        <div>{p.tip}<small>{stamp(p.start)} – {stamp(p.end)}</small></div>
        <button disabled={!savedKey || busy} onClick={() => practice(p)}>Ćwicz w pętli</button>
      </div>)}
    </div>}
  </section>;
}

export function ScoreHistory({ project, revision }: { project: string; revision: number }) {
  const [scores, setScores] = useState<Progress[]>([]);
  useEffect(() => {
    let active = true;
    void listScores(project).then(rows => {
      if (active) setScores(rows.sort((a, b) => b.date - a.date));
    }).catch(() => setScores([]));
    return () => { active = false; };
  }, [project, revision]);
  if (!scores.length) return null;
  return <section aria-label="Historia postępów" className="coach-history">
    <h3>Historia postępów</h3>
    <p>Ostatni wynik każdego podejścia. Porównuj ten sam fragment w tej samej tonacji.</p>
    <ul>{scores.map(s => <li key={s.id}>
      <strong>{s.name}</strong> · {new Date(s.date).toLocaleString("pl-PL")}
      <small>{stamp(s.start)}–{stamp(s.end)} · {Math.round(s.tempo * 100)}% tempa · {s.semitones} półtonów</small>
      {s.part === "guitar" ? "Akordy" : "Intonacja"} {s.pitch}% · {s.part === "guitar" ? "Zmiany" : "Wejścia"} {s.timing === null ? "—" : `${s.timing}%`} · Pokrycie {s.coverage}%
    </li>)}</ul>
  </section>;
}
