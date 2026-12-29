import { apiFetch } from "./Session";
import { useEffect, useRef, useState } from "react";
import type { GuitarInput, GuitarReport } from "./guitarCoach";
import type { Harmony } from "./harmony";
import type { Take } from "./takes";
import { saveScore, type TakeKey } from "./takeStorage";
import type { Passage } from "./vocalCoach";

type Props = {
  project: string; take: Take; savedKey: TakeKey | null; busy: boolean; rate: number;
  practice: (passage: Passage) => void; refresh: () => void;
};

const stamp = (s: number) => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}`;

export function GuitarCoach({ project, take, savedKey, busy, rate, practice, refresh }: Props) {
  const session = useRef<AbortController | null>(null);
  const [running, setRunning] = useState(false);
  const [message, setMessage] = useState("");
  const [result, setResult] = useState<GuitarReport | null>(null);
  const { start, end, tempo, semitones, samples, shift } = take;

  useEffect(() => () => session.current?.abort(), []);
  useEffect(() => {
    if (!result || !savedKey) return;
    const { pitch, timing, coverage } = result;
    void saveScore(savedKey, {
      id: savedKey[1], name: savedKey[2], part: "guitar", date: Date.now(), pitch, timing, coverage,
      start, end: start + samples.length * tempo / rate, tempo, semitones,
    }).then(refresh).catch(() => setMessage("Nie udało się zapisać wyniku na tym urządzeniu."));
  }, [result, savedKey, refresh, rate, start, samples.length, tempo, semitones]);

  function stop() {
    session.current?.abort();
    session.current = null;
    setRunning(false);
  }

  async function analyze() {
    setRunning(true);
    setMessage("");
    setResult(null);
    const { signal } = session.current = new AbortController();
    const missing = "Zapisz akordy tego fragmentu w panelu „Tonacja i akordy”, a potem ponów ocenę.";
    function fail() {
      if (signal.aborted) return;
      stop();
      setMessage("Nie udało się ocenić gry. Sprawdź połączenie i spróbuj ponownie.");
    }
    try {
      const response = await apiFetch(`/api/projects/${project}/harmony`, { signal });
      if (!response.ok) return fail();
      const reference: Harmony | null = await response.json();
      if (signal.aborted) return;
      if (!reference?.changes?.length) { stop(); setMessage(missing); return; }
      // Capture is mono at 44.1 kHz. Transfer only the decimated copy.
      const mono = new Float32Array(Math.floor(samples.length / 4));
      for (let i = 0, j = 0; i < mono.length; i++, j += 4)
        mono[i] = (samples[j] + samples[j+1] + samples[j+2] + samples[j+3]) / 4;
      const input: GuitarInput = { samples: mono, rate: rate / 4, start, end, tempo, semitones,
        shift, part: "guitar", changes: reference.changes };
      const worker = new Worker(new URL("./guitarCoach.worker.ts", import.meta.url), { type: "module" });
      signal.addEventListener("abort", () => worker.terminate());
      worker.onerror = fail;
      worker.onmessage = ({ data }: MessageEvent<GuitarReport | "missing" | "unclear">) => {
        if (signal.aborted) return;
        stop();
        if (data === "missing") setMessage(missing);
        else if (data === "unclear") setMessage("Za mało rozpoznanych akordów. Zagraj pełne chwyty i sprawdź mikrofon.");
        else setResult(data);
      };
      worker.postMessage(input, [mono.buffer]);
    } catch { fail(); }
  }

  return <section className="coach">
    <div className="take-row">
      <h3>Nauczyciel gitary</h3>
      {running ? <button onClick={stop}>Anuluj analizę</button> :
        <button disabled={busy} onClick={analyze}>Oceń grę</button>}
    </div>
    <p>Porównanie z zapisanymi akordami w tonacji nagrania. Graj w słuchawkach, bez śpiewu. Arpeggia i dźwięki z głośników mogą zafałszować ocenę.</p>
    {running && <p role="status">Rozpoznaję akordy i zmiany chwytów…</p>}
    {message && <p role="status">{message}</p>}
    {result && <div role="region" aria-label="Wynik gry">
      <div className="coach-scores">
        <div>Akordy<strong aria-label="Akordy">{result.pitch}%</strong></div>
        <div>Zmiany<strong aria-label="Zmiany">{result.timing === null ? "—" : `${result.timing}%`}</strong></div>
        <div>Pokrycie<strong aria-label="Pokrycie">{result.coverage}%</strong></div>
      </div>
      <p>Oczekiwane brzmienia: {result.chords.join(", ")}. Akordy: zgodność w rozpoznanych miejscach. Pokrycie: część oznaczonego czasu, w której rozpoznano grę.</p>
      <p>{result.transitions ? `Rozpoznane zmiany: ${result.transitions}. Trafienie w czasie: ±150 ms.` : "Brak wyraźnych zmian do oceny rytmu."}</p>
      {!savedKey && <p>Zapisz podejście, aby zachować wynik i ćwiczyć w pętli.</p>}
      {result.passages.slice(0, 8).map(p => <div key={p.end + ":" + p.start + p.tip} className="coach-passage">
        <div>{p.tip}<small>{stamp(p.start)} – {stamp(p.end)}</small></div>
        <button disabled={!savedKey || busy} onClick={() => practice(p)}>Ćwicz w pętli</button>
      </div>)}
    </div>}
  </section>;
}
