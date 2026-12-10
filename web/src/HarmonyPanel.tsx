import { useEffect, useRef, useState } from "react";
import type { Buffers, TrackId } from "./audio";
import { chordNames, chordParts, editableChords, pitchNames } from "./harmony";
import type { Harmony } from "./harmony";

type Props = {
  projectId: string;
  buffers: Buffers;
  duration: number;
  time: number;
  semitones: number;
  seek: (time: number) => void;
  request: (path: string, init?: RequestInit) => Promise<Response>;
};

const empty: Harmony = { key: "", uncertain: true, changes: [] };
type Analysis = {
  available: boolean;
  status: "none" | "queued" | "running" | "ready" | "failed";
  error: string | null;
  result: Harmony["changes"] | null;
};
const openShapes: Record<string, (number | null)[]> = {
  C: [null, 3, 2, 0, 1, 0], D: [null, null, 0, 2, 3, 2], Dm: [null, null, 0, 2, 3, 1],
  E: [0, 2, 2, 1, 0, 0], Em: [0, 2, 2, 0, 0, 0], G: [3, 2, 0, 0, 0, 3],
  A: [null, 0, 2, 2, 2, 0], Am: [null, 0, 2, 2, 1, 0],
};

function guitarShape(chord: string) {
  if (openShapes[chord]) return openShapes[chord];
  const { pitch, quality } = chordParts(chord);
  const minor = quality.startsWith("m") && quality !== "maj7";
  const seventh = quality.endsWith("7");
  const fretE = (pitch + 8) % 12, fretA = (pitch + 3) % 12;
  return fretE <= fretA
    ? [fretE, fretE + 2, fretE + (seventh ? Number(quality === "maj7") : 2), fretE + (minor ? 0 : 1), fretE, fretE]
    : [null, fretA, fretA + 2, fretA + (seventh ? Number(quality === "maj7") : 2), fretA + (minor ? 1 : 2), fretA];
}

function transpose(chord: string, semitones: number) {
  const { pitch, quality } = chordParts(chord);
  return pitch < 0 ? "" : pitchNames[(pitch + semitones + 12) % 12] + quality;
}

function chordBox(chord: string) {
  return <table aria-label={`Chwyt ${chord}`}><caption>Chwyt {chord} · strój standardowy</caption>
    <thead><tr>{["E", "A", "D", "G", "B (H)", "e"].map((string) => <th key={string} scope="col">{string}</th>)}</tr></thead>
    <tbody><tr>{guitarShape(chord).map((fret, index) => <td key={index}>{fret ?? "×"}</td>)}</tr></tbody>
  </table>;
}

function analysisInput(buffers: Buffers) {
  const sources = (["instrumental", "bass", "guitar", "piano", "other", "a_bass", "a_other"] as TrackId[])
    .map((stem) => buffers[stem]).filter((buffer) => buffer !== undefined);
  const rate = sources[0].sampleRate;
  const stride = Math.max(1, Math.floor(rate / 11025));
  const samples = new Float32Array(Math.floor(sources[0].length / stride));
  for (const source of sources) {
    const left = source.getChannelData(0);
    const right = source.numberOfChannels > 1 ? source.getChannelData(1) : left;
    for (let i = 0; i < samples.length; i++) {
      let sum = 0;
      for (let j = 0; j < stride; j++) sum += left[i * stride + j] + right[i * stride + j];
      samples[i] += sum / (2 * stride);
    }
  }
  return { samples, sampleRate: rate / stride };
}

export function HarmonyPanel({ projectId, buffers, duration, time, semitones, seek, request }: Props) {
  const [draft, setDraft] = useState<Harmony | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const activeWorker = useRef<Worker | null>(null);
  const path = `/api/projects/${projectId}/harmony`;
  const waiting = analysis?.status === "queued" || analysis?.status === "running";
  useEffect(() => {
    const controller = new AbortController();
    void request(path, { signal: controller.signal }).then((response) => response.json())
      .then((saved: Harmony | null) => { if (!controller.signal.aborted) setDraft(saved ?? empty); })
      .catch(() => { if (!controller.signal.aborted) setError("Nie udało się odczytać zapisanych akordów."); });
    return () => { controller.abort(); activeWorker.current?.terminate(); };
  }, [path, request]);

  useEffect(() => {
    const controller = new AbortController();
    const refresh = async () => {
      try {
        const next: Analysis = await (await request(`${path}/analysis`, { signal: controller.signal })).json();
        if (!controller.signal.aborted) setAnalysis(next);
      } catch {
        if (!controller.signal.aborted && waiting) setError("Nie udało się odczytać postępu analizy akordów.");
      }
    };
    if (!waiting) void refresh();
    else {
      const interval = window.setInterval(() => void refresh(), 2500);
      return () => { controller.abort(); window.clearInterval(interval); };
    }
    return () => controller.abort();
  }, [path, request, waiting]);

  async function enqueueAnalysis() {
    setBusy(true);
    setError("");
    try {
      await request(`${path}/analysis`, { method: "POST", headers: { "X-Song2Me-Request": "1" } });
      setAnalysis({ available: true, status: "queued", error: null, result: null });
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Nie udało się zlecić analizy.");
    } finally { setBusy(false); }
  }

  function analyze() {
    if (draft && (draft.changes.length || draft.key) &&
      !window.confirm("Zastąpić akordy i ich czasy w edytorze nową propozycją? Zapisany wynik zmieni się dopiero po zapisie.")) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const input = analysisInput(buffers);
      const worker = new Worker(new URL("./harmony.worker.ts", import.meta.url), { type: "module" });
      activeWorker.current = worker;
      function stop() {
        worker.terminate();
        activeWorker.current = null;
        setBusy(false);
      }
      worker.onmessage = ({ data }: MessageEvent<Harmony>) => {
        setDraft(data);
        setMessage(data.key || data.changes.length ? "Sprawdź propozycję przed zapisaniem." : "Nie udało się pewnie rozpoznać harmonii. Możesz wpisać ją ręcznie.");
        stop();
      };
      worker.onerror = () => { setError("Nie udało się przeanalizować ścieżek."); stop(); };
      worker.postMessage(input, [input.samples.buffer]);
    } catch {
      activeWorker.current?.terminate();
      activeWorker.current = null;
      setBusy(false);
      setError("Nie udało się przeanalizować ścieżek.");
    }
  }

  async function save() {
    setBusy(true);
    setMessage("");
    setError("");
    try {
      await request(path, { method: "PUT", headers: { "X-Song2Me-Request": "1", "Content-Type": "application/json" }, body: JSON.stringify(draft) });
      setMessage("Zapisano tonację i akordy.");
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Nie udało się zapisać akordów.");
    } finally { setBusy(false); }
  }

  const changes = draft?.changes ?? [];
  const current = changes.reduce((index, item, i) => item.time <= time ? i : index, -1);
  const chord = transpose(changes[current]?.chord ?? "", semitones);
  const valid = changes.every(({ time }, index) => time >= 0 && time < duration && (!index || time > changes[index - 1].time));
  const position = Math.floor(time * 100) / 100;
  const options = <><option value="">—</option>{chordNames.map((name) => <option key={name}>{name}</option>)}</>;
  function change(index: number, patch: Partial<Harmony["changes"][number]>) {
    if (draft) setDraft({ ...draft, changes: changes.map((item, i) => i === index ? { ...item, ...patch } : item) });
  }

  return <section className="karaoke-panel" aria-label="Tonacja i akordy">
    <h3>Tonacja i akordy</h3>
    <p>Analiza jest propozycją. „—” oznacza brak rozpoznanego akordu. Chwyty są podane jako progi od najgrubszej do najcieńszej struny; × oznacza strunę pomijaną.</p>
    <div className="karaoke-actions">
      <button disabled={busy || !draft} onClick={analyze}>Rozpoznaj tonację i akordy</button>
      {draft && <label>Tonacja <select aria-label="Tonacja" disabled={busy} value={draft.key}
        onChange={(event) => setDraft({ ...draft, key: event.target.value, uncertain: false })}>{options}</select></label>}
      {draft?.key && draft.uncertain && <small>Tonacja niepewna</small>}
      {draft?.key && semitones !== 0 && <small>Tonacja odsłuchu: {transpose(draft.key, semitones)}</small>}
    </div>
    {analysis?.available && <div className="karaoke-actions">
      <button disabled={busy || waiting} onClick={() => void enqueueAnalysis()}>Rozpoznaj rozszerzone akordy</button>
      {waiting && <span role="status">{analysis.status === "queued" ? "Analiza akordów czeka w kolejce." : "Trwa rozszerzona analiza akordów."}</span>}
      {analysis.error && <span role="alert">{analysis.error}</span>}
      {analysis.result?.length ? <button disabled={busy || !draft} onClick={() => {
        if (!draft || !analysis.result) return;
        if (draft.changes.length && !window.confirm("Wczytać propozycję do edytora? Zapisane akordy zmienią się dopiero po zapisie.")) return;
        setDraft({ ...draft, changes: analysis.result });
        setMessage("Wczytano propozycję akordów. Sprawdź ją przed zapisaniem.");
      }}>Wczytaj propozycję akordów</button> : null}
    </div>}
    {chord && chordBox(chord)}
    {changes[current + 1] && <p>Następny akord: {transpose(changes[current + 1].chord, semitones) || "—"}</p>}
    <div className="karaoke-actions">
      <button disabled={!draft || busy || changes.length >= 1200 || position >= duration || changes.some((item) => item.time === position)}
        onClick={() => draft && setDraft({ ...draft, changes: [...changes, { time: position, chord: "" }].sort((a, b) => a.time - b.time) })}>Dodaj znacznik tutaj</button>
      <button disabled={!draft || busy || !valid} onClick={() => void save()}>Zapisz akordy</button>
    </div>
    {!valid && <p role="alert">Czasy muszą rosnąć i mieścić się w obrębie utworu.</p>}
    {busy && <p role="status">Przetwarzanie…</p>}
    {message && <p role="status">{message}</p>}
    {error && <p role="alert">{error}</p>}
    {!!changes.length && <details open>
      <summary>Znaczniki akordów ({changes.length})</summary>
      <div className="karaoke-editor">{changes.map((item, index) => <div className="karaoke-word-timing" key={index}>
        <button aria-label={`Przejdź do akordu ${index + 1}`} disabled={busy || item.time < 0 || item.time >= duration} onClick={() => seek(item.time)}>▶</button>
        <label>Czas <input type="number" step="0.01" min="0" max={duration} aria-label={`Czas akordu ${index + 1}`}
          value={item.time} disabled={busy} onChange={(event) => change(index, { time: Number(event.target.value) })} /></label>
        <label>Akord <select aria-label={`Akord ${index + 1}`} value={item.chord} disabled={busy}
           onChange={(event) => change(index, { chord: event.target.value })}>
          <option value="">—</option>{editableChords.map((name) => <option key={name}>{name}</option>)}
         </select></label>
         {semitones !== 0 && <span>Odsłuch: {transpose(item.chord, semitones) || "—"}</span>}
        <button aria-label={`Usuń akord ${index + 1}`} disabled={busy}
          onClick={() => draft && setDraft({ ...draft, changes: changes.filter((_, i) => i !== index) })}>Usuń</button>
      </div>)}</div>
    </details>}
  </section>;
}
