import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Headphones, MapPin, Trash2, AudioLines } from "lucide-react";
import { IconButton } from "./IconButton";
import {
  appendWindow, exportRiffMidi, gridFor, hasOverlappingPitch, positions, riffDraftKey, riffSamples,
  soundingEnds, stringConflict, suggestPositions, validRiffNote,
} from "./riffs";
import type { Bounds, RiffDraft, RiffInstrument, RiffNote, RiffRhythmSettings } from "./riffs";
import { riffBuffer } from "./audio";
import type { Buffers, Mix, RiffGuide } from "./audio";
import type { ExerciseResume } from "./practiceResume";
import { RiffRhythm } from "./RiffRhythm";
import { currentIndex } from "./songbook";
import { Fretboard } from "./Fretboard";
import { LearningView, type LearningTransport } from "./LearningView";
import { DraftNotice } from "./DraftNotice";
import {
  readRiffRanges, removeDraft, riffPrefix, riffScope, writeDraft, type LocalDraft, type RiffDraftRange,
} from "./draftStorage";

// A PUT outlives the editor when switching panels, instruments or projects.
const pendingSaves = new Map<string, Promise<Response>>();

// Changing the instrument need not change which local copy we recover on return.
export type RiffSelection = RiffDraftRange & { editing?: RiffInstrument };

type Props = {
  learning?: LearningTransport;
  projectId: string;
  fragmentId: string | null;
  showRefinement?: () => void;
  bounds: Bounds;
  duration: number;
  draftRange?: RiffSelection;
  selectDraftRange: (range: RiffSelection) => void;
  position: number;
  looping: boolean;
  buffers: Buffers;
  drafts: Map<string, LocalDraft<RiffDraft>>;
  request: (path: string, init?: RequestInit) => Promise<Response>;
  seek: (time: number, leaveLoop?: boolean) => void;
  readPlayhead: () => number;
  setGuide: (guide: RiffGuide | null) => void;
  openCoach?: (instrument: RiffInstrument, notes: RiffNote[]) => void;
  rehearsalInstrument?: RiffInstrument;
  rehearsalPhase: number | null;
  ladderTempo?: number;
  startRehearsal: (instrument: RiffInstrument, ladder?: boolean) => void;
  visible: boolean;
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
  const rehearsing = props.rehearsalInstrument !== undefined;
  const [fullSelected, setFull] = useState(false);
  const full = !rehearsing && fullSelected;
  const guitar = riffBuffer(props.buffers, "guitar");
  const bass = riffBuffer(props.buffers, "bass");
  const [selected, setInstrument] = useState<RiffInstrument>(() => {
    if (props.rehearsalInstrument) return props.rehearsalInstrument;
    const preferred = props.restoredExercise?.instrument ?? props.draftRange?.editing ?? props.draftRange?.instrument;
    if (preferred === "bass" && bass) return "bass";
    return guitar ? "guitar" : "bass";
  });
  const instrument = props.rehearsalInstrument ?? selected;
  const [restoreGuide, setRestoreGuide] = useState(
    rehearsing || (props.restoredExercise?.instrument === instrument && props.restoredExercise.guide),
  );
  const buffer = instrument === "guitar" ? guitar : bass;
  // A local source selects only the draft namespace. Only fragmentId enables
  // server reads and writes, even for a newly named fragment at the same A–B.
  const source = props.fragmentId ?? (props.draftRange?.instrument === instrument ? props.draftRange.source : null);
  const localId = riffDraftKey(props.projectId, props.bounds, instrument, full ? "full" : source);
  return <section className="karaoke-panel riff-panel" aria-label="Nuty i tabulatura">
    <label>Instrument <select disabled={rehearsing} value={instrument} onChange={(event) => {
      setRestoreGuide(false);
      const next = event.target.value as RiffInstrument;
      setInstrument(next);
      if (!props.fragmentId && props.draftRange) props.selectDraftRange({ ...props.draftRange, editing: next });
    }}>
      <option value="guitar" disabled={!guitar}>Gitara</option>
      <option value="bass" disabled={!bass}>Bas</option>
    </select></label>
    <label>Zakres tabulatury <select disabled={rehearsing} value={full ? "full" : "fragment"}
      onChange={event => setFull(event.target.value === "full")}>
      <option value="fragment">Fragment A–B</option>
      <option value="full">Cały utwór</option>
    </select></label>
    {!rehearsing && <DraftRanges key={`ranges-${localId}`} projectId={props.projectId} duration={props.duration}
      drafts={props.drafts} buffers={props.buffers}
      current={props.fragmentId ? "" : localId}
      selectDraftRange={range => {
        setFull(false);
        setRestoreGuide(false);
        setInstrument(range.instrument);
        props.selectDraftRange(range);
      }} />}
    {!guitar && <p>Do analizy gitary potrzebna jest osobna ścieżka.{" "}
      {props.showRefinement && <a href="#refinement" onClick={event => {
        event.preventDefault();
        props.showRefinement?.();
      }}>Przejdź do wydzielania gitary</a>}</p>}
    {buffer && <RiffEditor key={localId} {...props} full={full} source={source}
      bounds={full ? { start: 0, end: buffer.duration } : props.bounds}
      fragmentId={full ? null : props.fragmentId}
      instrument={instrument} buffer={buffer} restoreGuide={!full && restoreGuide} />}
  </section>;
}

function DraftRanges({ projectId, duration, drafts, current, buffers, selectDraftRange }:
  Pick<Props, "projectId" | "duration" | "drafts" | "buffers" | "selectDraftRange"> & { current: string }) {
  const read = useCallback(() => readRiffRanges(projectId, duration, current, drafts.keys()),
    [projectId, duration, current, drafts]);
  const [ranges, setRanges] = useState(read);
  useEffect(() => {
    const refresh = (event: StorageEvent) => {
      if (event.key === null || event.key.startsWith(riffPrefix(projectId))) setRanges(read());
    };
    window.addEventListener("storage", refresh);
    return () => window.removeEventListener("storage", refresh);
  }, [projectId, read]);
  if (!ranges.size) return null;
  return <div className="karaoke-actions">
    {Array.from(ranges, ([id, range]) => <button key={id} type="button" disabled={!riffBuffer(buffers, range.instrument)}
      onClick={() => selectDraftRange(range)}>
      Wybierz zakres szkicu: {range.instrument === "bass" ? "Bas" : "Gitara"} · {range.start.toFixed(3)}–{range.end.toFixed(3)} s
      {range.source && ` · z fragmentu ${range.source.slice(0, 8)}`}
    </button>)}
  </div>;
}

function RiffEditor({ projectId, fragmentId, bounds, position, looping, instrument, buffer, drafts, request, seek,
  readPlayhead, setGuide, listen, listenPitch, download, restoreGuide, exercisePlaying, exerciseTempo, exerciseTracks,
  visible, restoredExercise, rememberExercise, rehearsalPhase, startRehearsal, ladderTempo, openCoach, learning, full, source }:
  Props & { instrument: RiffInstrument; buffer: AudioBuffer; restoreGuide: boolean; full: boolean; source: string | null }) {
  const { start, end } = bounds;
  const fragment = full ? "full" : source;
  const draftKey = riffDraftKey(projectId, bounds, instrument, fragment);
  const scope = useMemo(() => riffScope(projectId, { start, end }, instrument, fragment),
    [projectId, start, end, instrument, fragment]);
  const [draft, setDraft] = useState<RiffDraft>(() => drafts.get(draftKey)?.value ?? { notes: [] });
  const { notes, rhythm } = draft;
  const [comparedNote, setComparedNote] = useState<RiffNote | null>(null);
  const [guideSelected, setGuideEnabled] = useState(restoreGuide);
  const rehearsing = rehearsalPhase !== null;
  const guideEnabled = rehearsing || guideSelected;
  const [learn, setLearn] = useState(false);
  const [busy, setBusy] = useState(false);
  const path = full ? `/api/projects/${projectId}/tabs/${instrument}` :
    fragmentId ? `/api/projects/${projectId}/fragments/${fragmentId}/riffs/${instrument}` : null;
  const [previousSave, setPreviousSave] = useState(() => path ? pendingSaves.get(path) : undefined);
  const [readState, setReadState] = useState<"loading" | "ready" | "failed">(path ? "loading" : "ready");
  const locked = busy || readState !== "ready";
  const [progress, setProgress] = useState(0);
  const [page, setPage] = useState(0);
  const maxNotes = full ? 20000 : 600;
  const size = full ? 40 : maxNotes;
  const pages = Math.ceil(notes.length / size);
  const offset = Math.max(0, Math.min(page, pages - 1)) * size;
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const workerRef = useRef<Worker | null>(null);
  const active = useRef(false);
  // The daily plan starts playback before mounting the editor.
  const wasPlaying = useRef(exercisePlaying);
  const hasPracticed = useRef(exercisePlaying && visible && restoredExercise?.instrument === instrument);
  const rangeValid = full || (bounds.end - bounds.start >= 0.05 && bounds.end - bounds.start <= 30.000001);
  const invalid = useMemo(() => notes.find(note => !validRiffNote(note, { start, end }, instrument)
    || note.duration > 30), [notes, start, end, instrument]);
  const valid = !invalid;
  const overlap = useMemo(() => valid && hasOverlappingPitch(notes), [valid, notes]);
  const conflict = useMemo(() => full && valid && stringConflict(notes), [full, valid, notes]);
  const timeline = useMemo(() => notes
    .filter((note) => validRiffNote(note, { start, end }, instrument))
    .sort((a, b) => a.time - b.time), [notes, start, end, instrument]);
  const simultaneous = !full && timeline.some((note, i) => i > 0 && note.time === timeline[i - 1].time);
  const highest = useMemo(() => Math.max(0, ...timeline.map(note => note.fret ?? 0)), [timeline]);
  let current: RiffNote | undefined;
  // Seek directly to the notes that can still be sounding, even after
  // a backwards jump. Include long notes while the user is editing them.
  const longest = useMemo(() => timeline.reduce((max, note) => Math.max(max, note.duration), 0), [timeline]);
  const ends = useMemo(() => soundingEnds(timeline), [timeline]);
  const last = currentIndex(timeline, position);
  let next: RiffNote | undefined = timeline[last + 1];
  const sounding: RiffNote[] = [];
  for (let i = Math.max(0, currentIndex(timeline, position - longest)); i <= last; i++) {
    const note = timeline[i];
    if (position < end && position < ends[i]) {
      sounding.push(note);
      if (!current || current.time < note.time) current = note;
    }
  }
  const wraps = !full && !next && looping && position >= start;
  if (wraps) next = timeline[0];

  const hasGuide = readState === "ready" && rangeValid && timeline.length > 0;
  useEffect(() => {
    if (!previousSave) return;
    let active = true;
    void previousSave.catch(() => {
      if (active) setError("Nie udało się zapisać tabulatury. Spróbuj ponownie.");
    }).finally(() => { if (active) setPreviousSave(undefined); });
    return () => { active = false; };
  }, [previousSave]);

  useEffect(() => {
    if (!guideEnabled || !hasGuide) return;
    setGuide({ start, end, notes: timeline });
    return () => setGuide(null);
  }, [guideEnabled, hasGuide, setGuide, start, end, timeline]);

  useEffect(() => {
    // Opening the tab during playback must not replace the last exercise.
    const startedHere = visible && exercisePlaying && !wasPlaying.current;
    wasPlaying.current = exercisePlaying;
    if (looping && (startedHere || rehearsing)) hasPracticed.current = true;
    if (!fragmentId || readState !== "ready" || !rangeValid || !looping || !hasPracticed.current) return;
    const tracks = Object.entries(exerciseTracks);
    rememberExercise(projectId, fragmentId, {
      instrument,
      tempo: exerciseTempo,
      muted: tracks.filter(([, track]) => track?.mute).map(([id]) => id),
      solo: tracks.filter(([, track]) => track?.solo).map(([id]) => id),
      guide: guideEnabled && hasGuide,
    });
  }, [visible, exercisePlaying, rehearsing, exerciseTempo, exerciseTracks, fragmentId, guideEnabled, hasGuide,
    instrument, readState, looping, projectId, rangeValid, rememberExercise]);

  useEffect(() => {
    if (!path || readState !== "loading") return;
    const controller = new AbortController();
    // A previous editor's PUT can clear the draft map while this GET is in flight.
    const hadDraft = drafts.has(draftKey);
    void request(path, { signal: controller.signal }).then(response => response.json())
      .then((saved: RiffDraft | null) => {
        if (controller.signal.aborted) return;
        if (saved !== null && !Array.isArray(saved.notes)) throw new Error("Nieprawidłowa tabulatura.");
        if (saved && !hadDraft && !drafts.has(draftKey)) setDraft(saved);
        setReadState("ready");
      }).catch(() => {
        if (!controller.signal.aborted) setReadState("failed");
      });
    return () => controller.abort();
  }, [path, request, drafts, draftKey, readState]);

  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
      workerRef.current?.terminate();
      workerRef.current = null;
    };
  }, []);

  const restore = useCallback((local: LocalDraft<RiffDraft>) => {
    drafts.set(draftKey, local);
    setDraft(local.value);
  }, [drafts, draftKey]);
  const edit = useCallback((value: RiffDraft) => {
    restore(writeDraft(scope, value, drafts.get(draftKey)));
  }, [scope, restore, drafts, draftKey]);

  const editRhythm = useCallback((value: RiffRhythmSettings | undefined) => {
    edit({ notes, rhythm: value });
    setMessage("");
  }, [edit, notes]);

  function finishAnalysis(errorText?: string, proposed?: RiffNote[]) {
    workerRef.current?.terminate();
    workerRef.current = null;
    setProgress(0);
    setBusy(false);
    if (errorText) setError(errorText);
    else if (proposed) {
      setPage(0);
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
    const collected: RiffNote[] = [];
    async function windowAt(from: number) {
      const to = full ? Math.min(end, from + 24) : end;
      const windowBounds = full ? { start: Math.max(0, from - 2), end: Math.min(end, to + 2) } : bounds;
      const worker = new Worker(new URL("./riffs.worker.ts", import.meta.url), { type: "module" });
      workerRef.current = worker;
      if (full) setProgress(1 + Math.floor(from / 24));
      worker.onmessage = ({ data }: MessageEvent<{ notes?: RiffNote[]; error?: string }>) => {
        if (workerRef.current !== worker) return;
        if (!full || !data.notes) return finishAnalysis(data.error, data.notes);
        worker.terminate();
        appendWindow(collected, data.notes, { start: from, end: to });
        if (collected.length > maxNotes) return finishAnalysis("Wykryto ponad 20 000 nut. Wybierz fragment A–B.");
        if (to < end) void windowAt(to).catch(failed);
        else if (!collected.length) finishAnalysis("Nie wykryto nut. Dotychczasowy szkic pozostał bez zmian.");
        else finishAnalysis(undefined, suggestPositions(instrument, collected, .000001));
      };
      worker.onerror = () => {
        if (workerRef.current === worker) finishAnalysis("Nie udało się uruchomić analizy nut.");
      };
      try {
        const samples = await riffSamples(buffer, windowBounds);
        if (workerRef.current === worker) worker.postMessage({ samples, bounds: windowBounds, instrument, full }, [samples.buffer]);
      } catch {
        if (workerRef.current === worker) failed();
      }
    }
    function failed() {
      if (active.current) finishAnalysis("Nie udało się odczytać fragmentu ścieżki.");
    }
    await windowAt(start).catch(failed);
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
    if (!path || pendingSaves.has(path)) return;
    const local = drafts.get(draftKey);
    setBusy(true);
    setError("");
    try {
      const sorted = notes.map((note, index) => ({ note, correction: rhythm?.corrections[index] ?? null }))
        .sort((a, b) => a.note.time - b.note.time || a.note.pitch - b.note.pitch);
      const saved = {
        notes: sorted.map(({ note }) => note),
        rhythm: rhythm && { ...rhythm, corrections: sorted.map(({ correction }) => correction) },
      };
      const saving = request(path, { method: "PUT", headers: { "X-Song2Me-Request": "1", "Content-Type": "application/json" },
        body: JSON.stringify(saved) });
      pendingSaves.set(path, saving);
      await saving;
      if (local?.value === draft) {
        removeDraft(local.key);
        if (drafts.get(draftKey) === local) drafts.delete(draftKey);
      }
      if (!active.current) return;
      setDraft(saved);
      setMessage("Zapisano tabulaturę.");
    } catch (problem) {
      if (active.current) {
        setError(problem instanceof Error ? problem.message : "Nie udało się zapisać tabulatury.");
      }
    } finally {
      pendingSaves.delete(path);
      if (active.current) setBusy(false);
    }
  }

  return <>
    <p>Zakres {bounds.start.toFixed(2)}–{bounds.end.toFixed(2)} s · strój standardowy. Struny i progi to propozycja zagrania.</p>
    <DraftNotice scope={scope} current={drafts.get(draftKey)} disabled={locked || !!previousSave}
      restore={local => { restore(local); setPage(0); setMessage(""); }} />
    {drafts.has(draftKey) && <small>Niezapisane zmiany tabulatury.</small>}
    {full ? <p>{instrument === "guitar" ? "Gitara wielostrunowa" : "Linia basu"} · analiza lokalna od początku do końca.
      Sprawdź propozycję i zapisz ją w projekcie. Zmiana zakresu lub instrumentu przerywa analizę.</p> :
      <p>Rozpoznawanie najlepiej działa na pojedynczej linii melodycznej, np. riffie, solówce lub partii basu.
      Nowa nuta zaczyna się w miejscu odsłuchu, a poza fragmentem — w punkcie A.</p>}
    {!rangeValid && <p>Zaznacz fragment A–B o długości do 30 sekund.</p>}
    {!full && !fragmentId && (source
      ? <p>To lokalny zakres A–B ze szkicu fragmentu {source.slice(0, 8)}. Wybranie lub zapisanie innego fragmentu nie przeniesie do niego nut.</p>
      : <p>Aby zapisać nuty w projekcie, najpierw zapisz i wybierz fragment A–B w zakładce „Próba” w sekcji „Zapisane fragmenty”.</p>)}
    {progress > 0 && <div>
      <progress value={progress - 1} max={Math.ceil(end / 24)} aria-label="Postęp analizy" />
      <span> Odcinek {progress} z {Math.ceil(end / 24)} </span>
      <button type="button" onClick={() => { finishAnalysis(); setMessage("Anulowano analizę nut."); }}>Anuluj analizę nut</button>
    </div>}
    {readState === "failed" && <p role="alert">Nie udało się odczytać zapisanej tabulatury.{" "}
      <button type="button" onClick={() => setReadState("loading")}>Ponów odczyt</button></p>}
    <fieldset className="riff-editor" disabled={locked || !rangeValid}>
      <button type="button" onClick={() => void analyze()}>{full ? "Rozpoznaj cały utwór" : "Rozpoznaj nuty"}</button>
      <button type="button" disabled={notes.length >= maxNotes} onClick={() => {
        setPage(Math.floor(notes.length / size));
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
      {previousSave && <span role="status">Trwa poprzedni zapis tabulatury…</span>}
      <button type="button" disabled={!path || !!previousSave || !valid || overlap || !!conflict || Boolean(rhythm && !gridFor(rhythm, bounds))}
        onClick={() => { if (!full || notes.length || window.confirm("Zapisać pustą tabulaturę całego utworu?")) void save(); }}>Zapisz tabulaturę</button>
      <button type="button" disabled={!notes.length || !valid || overlap}
        onClick={() => void exportRiffMidi(notes, bounds.start, instrument).then((blob) => download(blob, full ? `${instrument}.mid` : "fragment.mid"))
          .catch(() => setError("Nie udało się zapisać pliku MIDI."))}>Pobierz MIDI</button>
      {!full && timeline.length > 0 && <button type="button" disabled={!learning} onClick={() => setLearn(true)}>Tryb nauki</button>}
      {!full && timeline.length > 0 && !looping && <small>Włącz pętlę A–B, aby otworzyć tryb nauki.</small>}
      {learn && learning && <LearningView {...learning} projectId={projectId} request={request}
        position={position} bounds={bounds} notes={timeline} instrument={instrument} sounding={sounding} next={next}
        close={() => setLearn(false)} seek={seek} />}
      {!full && timeline.length > 0 && <button type="button" disabled={!openCoach || !valid || simultaneous}
        onClick={() => openCoach?.(instrument, timeline)}>Trener riffu</button>}
      {simultaneous && <small>Trener wymaga pojedynczych nut zamiast akordów.</small>}
      {timeline.length > 0 && <div className="riff-follow" role="group" aria-label="Nuty podczas odtwarzania">
        <strong>Teraz: {current ? full ? sounding.map(fingeringLabel).join(" / ") : fingeringLabel(current) : "pauza"}</strong>
        <span>{wraps ? "Po powrocie do A" : "Następna"}: {next ? fingeringLabel(next) : "—"}</span>
        <Fretboard instrument={instrument} highest={highest} current={current} sounding={full ? sounding : undefined} next={next} />
        {!full && <label><input type="checkbox" checked={guideEnabled} disabled={rehearsalPhase !== null}
          onChange={(event) => setGuideEnabled(event.target.checked)} />
          Odtwarzaj nuty z tabulatury</label>}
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
      {full && notes.length > 0 && <div>
        <strong>Nuty {offset + 1}–{Math.min(notes.length, offset + size)} z {notes.length} </strong>
        {pages > 1 && <>
          <button type="button" disabled={!offset} onClick={() => setPage(offset / size - 1)}>Poprzednie</button>
          <button type="button" disabled={offset + size >= notes.length} onClick={() => setPage(offset / size + 1)}>Następne</button>
          <button type="button" disabled={!current && !next}
            onClick={() => setPage(Math.floor(notes.indexOf((current ?? next)!) / size))}>Pokaż miejsce odsłuchu</button>
        </>}
        {(invalid || conflict) && <button type="button" onClick={() => setPage(Math.floor(notes.indexOf((invalid || conflict) as RiffNote) / size))}>
          Pokaż błąd</button>}
      </div>}
      {notes.length > 0 && <div className="riff-table"><table>
        <caption>Tabulatura · struna 1 jest najwyższa</caption>
        <thead><tr>{["Czas (s)", "Długość (s)", "Nuta MIDI", "Struna", "Próg", "Odsłuch i edycja"]
          .map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{notes.slice(offset, offset + size).map((note, i) => {
          const index = offset + i;
          const number = index + 1;
          const editable = [
            { label: "Czas", key: "time", min: bounds.start, max: bounds.end, step: 0.001 },
            { label: "Długość", key: "duration", min: 0.001, max: 30, step: 0.001 },
            { label: "MIDI", key: "pitch", min: 0, max: 127, step: 1 },
          ] as const;
          return <Fragment key={index}><tr aria-current={(full ? sounding.includes(note) : note === current) ? true : undefined}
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
              <IconButton icon={MapPin} label={`Przejdź do nuty ${number}`} disabled={!validRiffNote(note, bounds, instrument)}
                onClick={() => seek(note.time, full)} />
              <IconButton icon={Headphones} label={`Odsłuchaj nutę ${number}`} disabled={!validRiffNote(note, bounds, instrument)}
                onClick={() => listen(instrument, note)} />
              <IconButton icon={AudioLines} label={`Porównaj wysokość nuty ${number}`} aria-expanded={comparedNote === note}
                disabled={!validRiffNote(note, bounds, instrument)}
                onClick={() => setComparedNote(comparedNote === note ? null : note)}>Porównaj</IconButton>
              <IconButton icon={Trash2} label={`Usuń nutę ${number}`}
                onClick={() => {
                  edit({ notes: notes.filter((_, i) => i !== index),
                    rhythm: rhythm && { ...rhythm, corrections: rhythm.corrections.filter((_, i) => i !== index) } });
                  setMessage("");
                }} />
            </td>
          </tr>
            {comparedNote === note && <PitchComparison note={note} number={number} instrument={instrument}
              listen={() => listen(instrument, note)} listenPitch={listenPitch}
              apply={(patch) => setComparedNote(update(index, patch))} />}
          </Fragment>;
        })}</tbody>
      </table></div>}
    </fieldset>
    {!full && rangeValid && <RiffRhythm notes={notes} bounds={bounds} instrument={instrument}
      seek={seek} download={download} disabled={locked} valid={valid} rhythm={rhythm}
      onChange={editRhythm} />}
    {!valid && <p>Popraw czasy nut i pozycje na gryfie przed zapisem.</p>}
    {conflict && <p>Nuta {notes.indexOf(conflict) + 1}: na tej strunie brzmi już inna nuta. Zmień strunę lub czas.</p>}
    {overlap && <p>Nuty o tej samej wysokości nie mogą się nakładać. Popraw ich czas lub długość.</p>}
    {(busy || readState === "loading" || message) && <p role="status">{busy ? "Przetwarzanie nut…" : readState === "loading" ? "Wczytywanie tabulatury…" : message}</p>}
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
