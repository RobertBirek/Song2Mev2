import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { exportRiffMidi, hasOverlappingPitch, positions, riffDraftKey, riffSamples, validRiffNote } from "./riffs";
import type { Bounds, RiffDraft, RiffInstrument, RiffNote, RiffRhythmSettings } from "./riffs";
import { riffBuffer } from "./audio";
import type { Buffers, Mix, RiffGuide } from "./audio";
import type { ExerciseResume } from "./practiceResume";
import { gridFor, RiffRhythm } from "./RiffRhythm";
import { Fretboard } from "./Fretboard";
import { LearningView, type LearningTransport } from "./LearningView";

type Props = {
  learning?: LearningTransport;
  projectId: string;
  fragmentId: string | null;
  canRefine: boolean;
  bounds: Bounds;
  position: number;
  looping: boolean;
  buffers: Buffers;
  drafts: Map<string, RiffDraft>;
  request: (path: string, init?: RequestInit) => Promise<Response>;
  seek: (time: number) => void;
  readPlayhead: () => number;
  setGuide: (guide: RiffGuide | null) => void;
  openCoach?: (instrument: RiffInstrument, notes: RiffNote[]) => void;
  rehearsalPhase: number | null;
  ladderTempo?: number;
  startRehearsal: (instrument: RiffInstrument, ladder?: boolean) => void;
  exercisePlaying: boolean;
  exerciseTempo: number;
  exerciseTracks: Mix["tracks"];
  restoredExercise: ExerciseResume | null;
  rememberExercise: (project: string, fragment: string, settings: ExerciseResume) => void;
  listen: (instrument: RiffInstrument, note: RiffNote) => void;
  listenPitch: (pitch: number) => void;
  download: (blob: Blob, name: string) => void;
};

export function RiffPanel(props: Props) {
  const guitar = riffBuffer(props.buffers, "guitar");
  const bass = riffBuffer(props.buffers, "bass");
  const [instrument, setInstrument] = useState<RiffInstrument>(() => {
    if (props.restoredExercise?.instrument === "bass" && bass) return "bass";
    return guitar ? "guitar" : "bass";
  });
  const [restoreGuide, setRestoreGuide] = useState(
    props.restoredExercise?.instrument === instrument && props.restoredExercise.guide,
  );
  const buffer = instrument === "guitar" ? guitar : bass;
  return <section className="karaoke-panel riff-panel" aria-label="Nuty i tabulatura">
    <label>Instrument <select value={instrument} onChange={(event) => {
      setRestoreGuide(false);
      setInstrument(event.target.value as RiffInstrument);
    }}>
      <option value="guitar" disabled={!guitar}>Gitara</option>
      <option value="bass" disabled={!bass}>Bas</option>
    </select></label>
    {!guitar && <p>Do analizy gitary potrzebna jest osobna ścieżka.{" "}
      {props.canRefine && <a href="#refinement">Przejdź do wydzielania gitary</a>}</p>}
    {buffer && <RiffEditor key={instrument} {...props} instrument={instrument} buffer={buffer} restoreGuide={restoreGuide} />}
  </section>;
}

function RiffEditor({ projectId, fragmentId, bounds, position, looping, instrument, buffer, drafts, request, seek,
  readPlayhead, setGuide, listen, listenPitch, download, restoreGuide, exercisePlaying, exerciseTempo, exerciseTracks,
  rememberExercise, rehearsalPhase, startRehearsal, ladderTempo, openCoach, learning }:
  Props & { instrument: RiffInstrument; buffer: AudioBuffer; restoreGuide: boolean }) {
  const draftKey = riffDraftKey(projectId, bounds, instrument, fragmentId);
  const [draft, setDraft] = useState<RiffDraft>(() => drafts.get(draftKey) ?? { notes: [] });
  const { notes, rhythm } = draft;
  const [comparedNote, setComparedNote] = useState<RiffNote | null>(null);
  const [guideEnabled, setGuideEnabled] = useState(restoreGuide);
  const [learn, setLearn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(Boolean(fragmentId));
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const workerRef = useRef<Worker | null>(null);
  const active = useRef(false);
  const hasPracticed = useRef(false);
  const path = fragmentId ? `/api/projects/${projectId}/fragments/${fragmentId}/riffs/${instrument}` : null;
  const rangeValid = bounds.end - bounds.start >= 0.05 && bounds.end - bounds.start <= 30.000001;
  const valid = notes.every((note) => validRiffNote(note, bounds, instrument));
  const overlap = valid && hasOverlappingPitch(notes);
  const { start, end } = bounds;
  const timeline = useMemo(() => notes
    .filter((note) => validRiffNote(note, { start, end }, instrument))
    .sort((a, b) => a.time - b.time), [notes, start, end, instrument]);
  const simultaneous = timeline.some((note, i) => i > 0 && note.time === timeline[i - 1].time);
  const highest = useMemo(() => Math.max(0, ...timeline.map(note => note.fret ?? 0)), [timeline]);
  let current: RiffNote | undefined;
  let next: RiffNote | undefined;
  for (const note of timeline) {
    if (note.time > position) {
      next = note;
      break;
    }
    if (position < end && position < note.time + note.duration && (!current || current.time < note.time)) {
      current = note;
    }
  }
  const wraps = !next && looping && position >= start;
  if (wraps) next = timeline[0];

  const hasGuide = rangeValid && timeline.length > 0;
  useEffect(() => {
    if (!guideEnabled || !hasGuide) return;
    setGuide({ start, end, notes: timeline });
    return () => setGuide(null);
  }, [guideEnabled, hasGuide, setGuide, start, end, timeline]);

  useEffect(() => {
    if (exercisePlaying && looping) hasPracticed.current = true;
    if (!fragmentId || loading || !rangeValid || !looping || !hasPracticed.current) return;
    const tracks = Object.entries(exerciseTracks);
    rememberExercise(projectId, fragmentId, {
      instrument,
      tempo: exerciseTempo,
      muted: tracks.filter(([, track]) => track?.mute).map(([id]) => id),
      solo: tracks.filter(([, track]) => track?.solo).map(([id]) => id),
      guide: guideEnabled && hasGuide,
    });
  }, [exercisePlaying, exerciseTempo, exerciseTracks, fragmentId, guideEnabled, hasGuide,
    instrument, loading, looping, projectId, rangeValid, rememberExercise]);

  useEffect(() => {
    active.current = true;
    const controller = new AbortController();
    if (path) {
      void request(path, { signal: controller.signal }).then((response) => response.json())
        .then((saved: RiffDraft | null) => {
          if (!controller.signal.aborted && saved && !drafts.has(draftKey)) setDraft(saved);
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

  const edit = useCallback((value: RiffDraft) => {
    drafts.set(draftKey, value);
    setDraft(value);
  }, [drafts, draftKey]);

  const editRhythm = useCallback((value: RiffRhythmSettings | undefined) => {
    edit({ notes, rhythm: value });
    setMessage("");
  }, [edit, notes]);

  function finishAnalysis(errorText?: string, proposed?: RiffNote[]) {
    workerRef.current?.terminate();
    workerRef.current = null;
    setBusy(false);
    if (errorText) setError(errorText);
    else if (proposed) {
      edit({ notes: proposed, rhythm: rhythm && { ...rhythm, corrections: proposed.map(() => null) } });
      setMessage(proposed.length ? "Sprawdź szkic nut i proponowane struny oraz progi."
        : "Nie wykryto nut. Spróbuj krótszego fragmentu lub dodaj je ręcznie.");
    }
  }

  async function analyze() {
    if (notes.length && !window.confirm("Zastąpić nuty i ich korekty rytmu w edytorze? Zapisana tabulatura zmieni się dopiero po zapisie.")) return;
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
    const updated = { ...notes[index], ...patch };
    const resetCorrection = ("time" in patch && patch.time !== notes[index].time) ||
      ("duration" in patch && patch.duration !== notes[index].duration);
    edit({
      notes: notes.map((note, i) => i === index ? updated : note),
      rhythm: rhythm && resetCorrection ? {
        ...rhythm, corrections: rhythm.corrections.map((item, i) => i === index ? null : item),
      } : rhythm,
    });
    return updated;
  }

  async function save() {
    if (!path) return;
    setBusy(true);
    setError("");
    try {
      const sorted = notes.map((note, index) => ({ note, correction: rhythm?.corrections[index] ?? null }))
        .sort((a, b) => a.note.time - b.note.time || a.note.pitch - b.note.pitch);
      const saved = {
        notes: sorted.map(({ note }) => note),
        rhythm: rhythm && { ...rhythm, corrections: sorted.map(({ correction }) => correction) },
      };
      await request(path, { method: "PUT", headers: { "X-Song2Me-Request": "1", "Content-Type": "application/json" },
        body: JSON.stringify(saved) });
      if (drafts.get(draftKey) === draft) drafts.delete(draftKey);
      if (!active.current) return;
      setDraft(saved);
      setMessage("Zapisano tabulaturę.");
    } catch (problem) {
      if (active.current) {
        setError(problem instanceof Error ? problem.message : "Nie udało się zapisać tabulatury.");
      }
    } finally { if (active.current) setBusy(false); }
  }

  return <>
    <p>Zakres {bounds.start.toFixed(2)}–{bounds.end.toFixed(2)} s · strój standardowy. Struny i progi to propozycja zagrania.</p>
    <p>Rozpoznawanie najlepiej działa na pojedynczej linii melodycznej, np. riffie, solówce lub partii basu.
      Nowa nuta zaczyna się w miejscu odsłuchu, a poza fragmentem — w punkcie A.</p>
    {!rangeValid && <p>Zaznacz fragment A–B o długości do 30 sekund.</p>}
    {!fragmentId && <p>Aby zapisać nuty w projekcie, najpierw zapisz i wybierz fragment A–B w sekcji „Zapisane fragmenty”.</p>}
    <fieldset className="riff-editor" disabled={busy || loading || !rangeValid}>
      <button type="button" onClick={() => void analyze()}>Rozpoznaj nuty</button>
      <button type="button" disabled={notes.length >= 600} onClick={() => {
        const playhead = readPlayhead();
        const rounded = Math.round(playhead * 1000) / 1000;
        const time = playhead >= bounds.start && playhead < bounds.end
          ? (rounded >= bounds.start && rounded < bounds.end ? rounded : playhead)
          : bounds.start;
        const note = { time, duration: Math.min(0.25, bounds.end - time),
          pitch: instrument === "guitar" ? 64 : 43, string: 1, fret: 0 };
        edit({ notes: [...notes, note], rhythm: rhythm && { ...rhythm, corrections: [...rhythm.corrections, null] } });
        setMessage("");
      }}>Dodaj nutę</button>
      <button type="button" disabled={!path || !valid || overlap || Boolean(rhythm && !gridFor(rhythm, bounds))}
        onClick={() => void save()}>Zapisz tabulaturę</button>
      <button type="button" disabled={!notes.length || !valid || overlap}
        onClick={() => void exportRiffMidi(notes, bounds.start, instrument).then((blob) => download(blob, "fragment.mid"))
          .catch(() => setError("Nie udało się zapisać pliku MIDI."))}>Pobierz MIDI</button>
      {timeline.length > 0 && <button type="button" disabled={!learning} onClick={() => setLearn(true)}>Tryb nauki</button>}
      {timeline.length > 0 && !looping && <small>Włącz pętlę A–B, aby otworzyć tryb nauki.</small>}
      {learn && learning && <LearningView {...learning} projectId={projectId} request={request}
        position={position} bounds={bounds} notes={timeline} instrument={instrument} current={current} next={next}
        close={() => setLearn(false)} seek={seek} />}
      {timeline.length > 0 && <button type="button" disabled={!openCoach || !valid || simultaneous}
        onClick={() => openCoach?.(instrument, timeline)}>Trener riffu</button>}
      {simultaneous && <small>Trener wymaga pojedynczych nut zamiast akordów.</small>}
      {timeline.length > 0 && <div className="riff-follow" role="group" aria-label="Nuty podczas odtwarzania">
        <strong>Teraz: {current ? fingeringLabel(current) : "pauza"}</strong>
        <span>{wraps ? "Po powrocie do A" : "Następna"}: {next ? fingeringLabel(next) : "—"}</span>
        <Fretboard instrument={instrument} highest={highest} current={current} next={next} />
        <label><input type="checkbox" checked={guideEnabled} onChange={(event) => setGuideEnabled(event.target.checked)} />
          Odtwarzaj nuty z tabulatury</label>
        {guideEnabled && <small>Aby ćwiczyć z samą tabulaturą i podkładem, wycisz oryginalną partię przyciskiem M.</small>}
        {looping && guideEnabled && <div>
          <button type="button" disabled={rehearsalPhase !== null}
            onClick={() => startRehearsal(instrument)}>Posłuchaj i zagraj</button>
          <button type="button" disabled={rehearsalPhase !== null}
            onClick={() => startRehearsal(instrument, true)}>Drabinka 1+3: 60–100%</button>
          <div><small>Jedna pętla z tabulaturą, trzy z podkładem. Wybrany instrument jest na ten czas wyciszony.
            Drabinka powtarza cykl przy 60%, 70%, 80%, 90% i 100% tempa.</small></div>
        </div>}
        {rehearsalPhase !== null && rehearsalPhase < 4 &&
          <span role="status">{ladderTempo && `${Math.round(ladderTempo * 100)}% · `}{rehearsalPhase === 0 ? "Posłuchaj tabulatury: 1 z 1" : `Graj z podkładem: ${rehearsalPhase} z 3`}</span>}
      </div>}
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
          return <Fragment key={index}><tr aria-current={note === current ? true : undefined}
            className={note === next && note !== current ? "riff-next" : undefined}>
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
              <button type="button" aria-label={`Porównaj wysokość nuty ${number}`} aria-expanded={comparedNote === note}
                disabled={!validRiffNote(note, bounds, instrument)}
                onClick={() => setComparedNote(comparedNote === note ? null : note)}>Porównaj</button>
              <button type="button" aria-label={`Usuń nutę ${number}`}
                onClick={() => {
                  edit({ notes: notes.filter((_, i) => i !== index),
                    rhythm: rhythm && { ...rhythm, corrections: rhythm.corrections.filter((_, i) => i !== index) } });
                  setMessage("");
                }}>Usuń</button>
            </td>
          </tr>
            {comparedNote === note && <PitchComparison note={note} number={number} instrument={instrument}
              listen={() => listen(instrument, note)} listenPitch={listenPitch}
              apply={(patch) => setComparedNote(update(index, patch))} />}
          </Fragment>;
        })}</tbody>
      </table></div>}
    </fieldset>
    {rangeValid && <RiffRhythm notes={notes} bounds={bounds} instrument={instrument}
      seek={seek} download={download} disabled={busy || loading} valid={valid} rhythm={rhythm}
      onChange={editRhythm} />}
    {!valid && <p>Popraw czasy nut i pozycje na gryfie przed zapisem.</p>}
    {overlap && <p>Nuty o tej samej wysokości nie mogą się nakładać. Popraw ich czas lub długość.</p>}
    {(busy || loading || message) && <p role="status">{busy ? "Przetwarzanie nut…" : loading ? "Wczytywanie tabulatury…" : message}</p>}
    {error && <p role="alert">{error}</p>}
  </>;
}

function fingeringLabel(note: RiffNote) {
  return note.string === null || note.fret === null
    ? `MIDI ${note.pitch} · bez palcowania`
    : `struna ${note.string} · próg ${note.fret}`;
}

function PitchComparison({ note, number, instrument, listen, listenPitch, apply }: {
  note: RiffNote;
  number: number;
  instrument: RiffInstrument;
  listen: () => void;
  listenPitch: (pitch: number) => void;
  apply: (patch: Pick<RiffNote, "pitch" | "string" | "fret">) => void;
}) {
  const [pitch, setPitch] = useState(note.pitch);
  const choices = positions(instrument, pitch);
  const position = choices.find(({ string }) => string === note.string) ?? choices[0];
  return <tr><td colSpan={6}>
    <div className="pitch-comparison" role="group" aria-label={`Porównanie nuty ${number}`}>
      <button type="button" onClick={listen}>Odsłuchaj nagranie</button>
      <button type="button" onClick={() => listenPitch(pitch)}>Odsłuchaj wysokość</button>
      {[-1, 1].map((step) => <button key={step} type="button" disabled={pitch + step < 0 || pitch + step > 127}
        onClick={() => { setPitch(pitch + step); listenPitch(pitch + step); }}>{step < 0 ? "−" : "+"} półton</button>)}
      <span aria-live="polite">MIDI: {note.pitch === pitch ? pitch : `${note.pitch} → ${pitch}`}
        {!position && " · poza zakresem gryfu"}</span>
      <button type="button" disabled={!position || pitch === note.pitch}
        onClick={() => apply({ pitch, ...position! })}>Zastosuj wysokość</button>
    </div>
  </td></tr>;
}
