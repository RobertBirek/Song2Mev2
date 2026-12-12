import { useEffect, useRef, useState } from "react";
import { exportRiffMidi, hasOverlappingPitch, positions, riffDraftKey, riffSamples, validRiffNote } from "./riffs";
import type { Bounds, RiffInstrument, RiffNote } from "./riffs";
import { riffBuffer } from "./audio";
import type { Buffers } from "./audio";
import { RiffRhythm } from "./RiffRhythm";

type Props = {
  projectId: string;
  fragmentId: string | null;
  canRefine: boolean;
  bounds: Bounds;
  buffers: Buffers;
  drafts: Map<string, RiffNote[]>;
  request: (path: string, init?: RequestInit) => Promise<Response>;
  seek: (time: number) => void;
  listen: (instrument: RiffInstrument, note: RiffNote) => void;
  download: (blob: Blob, name: string) => void;
};

export function RiffPanel(props: Props) {
  const guitar = riffBuffer(props.buffers, "guitar");
  const bass = riffBuffer(props.buffers, "bass");
  const [instrument, setInstrument] = useState<RiffInstrument>(guitar ? "guitar" : "bass");
  const buffer = instrument === "guitar" ? guitar : bass;
  return <section className="karaoke-panel riff-panel" aria-label="Nuty i tabulatura">
    <label>Instrument <select value={instrument} onChange={(event) => setInstrument(event.target.value as RiffInstrument)}>
      <option value="guitar" disabled={!guitar}>Gitara</option>
      <option value="bass" disabled={!bass}>Bas</option>
    </select></label>
    {!guitar && <p>Do analizy gitary potrzebna jest osobna ścieżka.{" "}
      {props.canRefine && <a href="#refinement">Przejdź do wydzielania gitary</a>}</p>}
    {buffer && <RiffEditor key={instrument} {...props} instrument={instrument} buffer={buffer} />}
  </section>;
}

function RiffEditor({ projectId, fragmentId, bounds, instrument, buffer, drafts, request, seek, listen, download }:
  Props & { instrument: RiffInstrument; buffer: AudioBuffer }) {
  const draftKey = riffDraftKey(projectId, bounds, instrument, fragmentId);
  const [notes, setNotes] = useState<RiffNote[]>(() => drafts.get(draftKey) ?? []);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(Boolean(fragmentId));
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const workerRef = useRef<Worker | null>(null);
  const active = useRef(false);
  const path = fragmentId ? `/api/projects/${projectId}/fragments/${fragmentId}/riffs/${instrument}` : null;
  const rangeValid = bounds.end - bounds.start >= 0.05 && bounds.end - bounds.start <= 30.000001;
  const valid = notes.every((note) => validRiffNote(note, bounds, instrument));
  const overlap = valid && hasOverlappingPitch(notes);

  useEffect(() => {
    active.current = true;
    const controller = new AbortController();
    if (path) {
      void request(path, { signal: controller.signal }).then((response) => response.json())
        .then((saved: { notes: RiffNote[] } | null) => {
          if (!controller.signal.aborted && saved && !drafts.has(draftKey)) setNotes(saved.notes);
        }).catch(() => {
          if (!controller.signal.aborted) setError("Nie udało się odczytać zapisanej tabulatury.");
        }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }
    return () => {
      active.current = false;
      controller.abort();
      workerRef.current?.terminate();
      workerRef.current = null;
    };
  }, [path, request, drafts, draftKey]);

  function edit(value: RiffNote[]) {
    drafts.set(draftKey, value);
    setNotes(value);
  }

  function finishAnalysis(errorText?: string, proposed?: RiffNote[]) {
    workerRef.current?.terminate();
    workerRef.current = null;
    setBusy(false);
    if (errorText) setError(errorText);
    else if (proposed) {
      edit(proposed);
      setMessage(proposed.length ? "Sprawdź szkic nut i proponowane struny oraz progi."
        : "Nie wykryto nut. Spróbuj krótszego fragmentu lub dodaj je ręcznie.");
    }
  }

  async function analyze() {
    if (notes.length && !window.confirm("Zastąpić szkic w edytorze? Zapisana tabulatura zmieni się dopiero po zapisie.")) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const samples = await riffSamples(buffer, bounds);
      if (!active.current) return;
      const worker = new Worker(new URL("./riffs.worker.ts", import.meta.url), { type: "module" });
      workerRef.current = worker;
      worker.onmessage = ({ data }: MessageEvent<{ notes?: RiffNote[]; error?: string }>) =>
        finishAnalysis(data.error, data.notes);
      worker.onerror = () => finishAnalysis("Nie udało się uruchomić analizy nut.");
      worker.postMessage({ samples, bounds, instrument }, [samples.buffer]);
    } catch {
      if (active.current) finishAnalysis("Nie udało się odczytać fragmentu ścieżki.");
    }
  }

  function update(index: number, patch: Partial<RiffNote>) {
    setMessage("");
    edit(notes.map((note, i) => i === index ? { ...note, ...patch } : note));
  }

  async function save() {
    if (!path) return;
    setBusy(true);
    setError("");
    try {
      const sorted = [...notes].sort((a, b) => a.time - b.time || a.pitch - b.pitch);
      await request(path, { method: "PUT", headers: { "X-Song2Me-Request": "1", "Content-Type": "application/json" },
        body: JSON.stringify({ notes: sorted }) });
      if (drafts.get(draftKey) === notes) drafts.delete(draftKey);
      if (!active.current) return;
      setNotes(sorted);
      setMessage("Zapisano tabulaturę.");
    } catch (problem) {
      if (active.current) {
        setError(problem instanceof Error ? problem.message : "Nie udało się zapisać tabulatury.");
      }
    } finally { if (active.current) setBusy(false); }
  }

  return <>
    <p>Zakres {bounds.start.toFixed(2)}–{bounds.end.toFixed(2)} s · strój standardowy. Struny i progi to propozycja zagrania.</p>
    <p>Rozpoznawanie najlepiej działa na pojedynczej linii melodycznej, np. riffie, solówce lub partii basu.</p>
    {!rangeValid && <p>Zaznacz fragment A–B o długości do 30 sekund.</p>}
    {!fragmentId && <p>Aby zapisać nuty w projekcie, najpierw zapisz i wybierz fragment A–B w sekcji „Zapisane fragmenty”.</p>}
    <fieldset className="riff-editor" disabled={busy || loading || !rangeValid}>
      <button type="button" onClick={() => void analyze()}>Rozpoznaj nuty</button>
      <button type="button" disabled={notes.length >= 600} onClick={() => {
        edit([...notes, { time: bounds.start, duration: Math.min(0.25, bounds.end - bounds.start),
          pitch: instrument === "guitar" ? 64 : 43, string: 1, fret: 0 }]);
        setMessage("");
      }}>Dodaj nutę</button>
      <button type="button" disabled={!path || !valid || overlap} onClick={() => void save()}>Zapisz tabulaturę</button>
      <button type="button" disabled={!notes.length || !valid || overlap}
        onClick={() => void exportRiffMidi(notes, bounds.start, instrument).then((blob) => download(blob, "fragment.mid"))
          .catch(() => setError("Nie udało się zapisać pliku MIDI."))}>Pobierz MIDI</button>
      {notes.length > 0 && <div className="riff-table"><table>
        <caption>Tabulatura · struna 1 jest najwyższa</caption>
        <thead><tr>{["Czas (s)", "Długość (s)", "Nuta MIDI", "Struna", "Próg", "Odsłuch i edycja"]
          .map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{notes.map((note, index) => {
          const number = index + 1;
          const editable = [
            { label: "Czas", key: "time", min: bounds.start, max: bounds.end, step: 0.001 },
            { label: "Długość", key: "duration", min: 0.001, max: 30, step: 0.001 },
            { label: "MIDI", key: "pitch", min: 0, max: 127, step: 1 },
          ] as const;
          return <tr key={index}>
            {editable.map(({ label, key, min, max, step }) => <td key={key}>
              <input aria-label={`${label} nuty ${number}`} type="number" min={min} max={max} step={step}
                value={Number.isFinite(note[key]) ? note[key] : ""} onChange={(event) => {
                  const value = event.target.valueAsNumber;
                  update(index, key === "pitch" ? { pitch: value, string: null, fret: null } : { [key]: value });
                }} />
            </td>)}
            <td><select aria-label={`Struna nuty ${number}`} value={note.string ?? ""} onChange={(event) => {
              const position = positions(instrument, note.pitch).find(({ string }) => string === Number(event.target.value));
              update(index, position ?? { string: null, fret: null });
            }}>
              <option value="">—</option>
              {positions(instrument, note.pitch).map(({ string }) => <option key={string} value={string}>{string}</option>)}
            </select></td>
            <td><input aria-label={`Próg nuty ${number}`} type="number" min="0" max="24" step="1"
              disabled={note.fret === null} value={note.fret ?? ""} onChange={(event) => {
                const fret = event.target.valueAsNumber;
                if (fret >= 0 && fret <= 24) update(index, { fret, pitch: note.pitch + fret - note.fret! });
              }} /></td>
            <td>
              <button type="button" aria-label={`Przejdź do nuty ${number}`} disabled={!validRiffNote(note, bounds, instrument)}
                onClick={() => seek(note.time)}>Przejdź</button>
              <button type="button" aria-label={`Odsłuchaj nutę ${number}`} disabled={!validRiffNote(note, bounds, instrument)}
                onClick={() => listen(instrument, note)}>Odsłuchaj</button>
              <button type="button" aria-label={`Usuń nutę ${number}`}
                onClick={() => { edit(notes.filter((_, i) => i !== index)); setMessage(""); }}>Usuń</button>
            </td>
          </tr>;
        })}</tbody>
      </table></div>}
    </fieldset>
    {rangeValid && <RiffRhythm notes={notes} bounds={bounds} instrument={instrument}
      seek={seek} download={download} disabled={busy || loading} valid={valid} />}
    {!valid && <p>Popraw czasy nut i pozycje na gryfie przed zapisem.</p>}
    {overlap && <p>Nuty o tej samej wysokości nie mogą się nakładać. Popraw ich czas lub długość.</p>}
    {(busy || loading || message) && <p role="status">{busy ? "Przetwarzanie nut…" : loading ? "Wczytywanie tabulatury…" : message}</p>}
    {error && <p role="alert">{error}</p>}
  </>;
}
