import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { VocalComparison, type Audition } from "./VocalComparison";
import { createRoot } from "react-dom/client";
import { exportPracticeWav, exportWav, Player } from "./audio";
import { savePractice } from "./offlinePractice";
import { BeatGrid, RhythmPanel } from "./RhythmPanel";
import { defaultRhythm, snapBar, tempoAt, type Rhythm } from "./beat";
import type { Mix, RiffGuide, Stem, Track, TrackId } from "./audio";
import { Waveform } from "./Waveform";
import { KaraokePanel } from "./KaraokePanel";
import { HarmonyPanel } from "./HarmonyPanel";
import type { Harmony } from "./harmony";
import {
  clearProjectDrafts, harmonyDrafts, lyricDrafts, riffScope, snapshotProjectDrafts, writeDraft, type LocalDraft,
} from "./draftStorage";
import { MissingProjectDrafts } from "./DraftNotice";
import { useProjectDrafts } from "./useProjectDrafts";
import { readSound, type Concert, type Sound } from "./Stage";
import { riffBuffer } from "./audio";
import { PracticePanel } from "./PracticePanel";
import { RecordingPanel } from "./RecordingPanel";
import { clearTakes, onProjectDeleted, pendingTakeCleanups, rememberProjectGeneration } from "./takeStorage";
import { storageKey as studioKey } from "./multitrack";
import { RiffPanel, type RiffSelection } from "./RiffPanel";
import { RiffCoach } from "./RiffCoach";
import { clearResults, resultKey, type PracticeBlock } from "./riffProgress";
import { DailyPractice } from "./DailyPractice";
import { SongPractice } from "./SongPractice";
import type { Section } from "./sections";
import { riffDraftKey } from "./riffs";
import type { Bounds, RiffDraft, RiffInstrument, RiffNote } from "./riffs";
import { BackingPanel } from "./BackingPanel";
import { riffLadder, type PracticeSettings } from "./practice";
import type { ExerciseResume } from "./practiceResume";
import { storeExercise } from "./practiceResume";
import type { LyricWord } from "./KaraokePanel";
import { KaraokeDisplay } from "./KaraokeDisplay";
import { SavedFragments } from "./SavedFragments";
import type { Fragment } from "./SavedFragments";
import { Setlist } from "./Setlist";
import type { SetlistTarget } from "./Setlist";
import { canLoadGroupA, loadProjectStems, projectTrackIds, projectTracks } from "./projectAudio";
import { MixPresets } from "./MixPresets";
import { MixEffectsPanel } from "./MixEffectsPanel";
import { StereoMeter } from "./StereoMeter";
import { useMixHistory } from "./useMixHistory";
import { useSetlists } from "./useSetlists";
import "./style.css";
import "./karaoke.css";

type SongMetadata = { title: string; artist: string; album: string; release_date: string; cover_url: string; genres: string; label: string; isrc: string; spotify_id: string; acr_id: string };
const emptyMetadata: SongMetadata = { title: "", artist: "", album: "", release_date: "", cover_url: "", genres: "", label: "", isrc: "", spotify_id: "", acr_id: "" };
type SeparationProgress = { phase: "loading" | "separating" | "saving"; percent: number | null; elapsed_seconds: number; remaining_seconds: number | null };
type Project = { id: string; name: string; status: string; error: string | null; mix: Mix | null; model?: string; audition?: Audition | null; stem_count?: number; progress?: number | null; metadata?: SongMetadata | null; has_cover?: boolean; lyrics?: { words: LyricWord[] } | null; separation_progress?: SeparationProgress | null; refinement?: { status: string; error: string | null; progress?: SeparationProgress | null } };
type Group = "a" | "b" | "c";
const groupNames: Record<Group, string> = { a: "A · 4 z oryginału", b: "B · 6 z oryginału", c: "C · 6 z pozostałych" };
const labels = { vocals: "Wokal", instrumental: "Podkład", bass: "Bas", drums: "Perkusja", guitar: "Gitara", piano: "Pianino", other: "Pozostałe" };
const colors = { vocals: "#eeaa7d", instrumental: "#86d9bd", bass: "#78d8ae", drums: "#e1c66c", guitar: "#75bce9", piano: "#f29bb3", other: "#b1a3f0" };
const baseStem = (id: TrackId) => id.includes("_") ? id.slice(2) as Stem : id as Stem;
const trackLabel = (id: TrackId) => id.includes("_") ? `${id[0].toUpperCase()} · ${labels[baseStem(id)]}` : labels[baseStem(id)];
const status = { uploaded: "Do odsłuchu", queued: "W kolejce", running: "Separacja w toku", ready: "Gotowy", failed: "Błąd" };
const youtubeFields = ["title", "artist", "album", "release_date"] as const;
const formatTime = (time: number) => {
  const seconds = Math.floor(time);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
};

function SeparationStatus({ progress, label }: { progress?: SeparationProgress | null; label: string }) {
  const phase = progress?.phase === "loading" ? "Ładowanie modelu"
    : progress?.phase === "separating" ? "Rozdzielanie ścieżek"
    : progress?.phase === "saving" ? "Zapisywanie ścieżek" : "Przygotowanie pliku";
  const percent = progress?.percent;
  return <div className="separation-progress">
    <small>{phase}{percent != null && ` · ${percent}%`}</small>
    <progress aria-label={label} max={100} value={percent ?? undefined} />
    {progress && <small>Czas pracy: {formatTime(progress.elapsed_seconds)}
      {progress.remaining_seconds != null && <> · <span>około {formatTime(progress.remaining_seconds)} do końca</span></>}
    </small>}
  </div>;
}

class HttpError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

async function request(path: string, init?: RequestInit) {
  const response = await fetch(path, init);
  if (!response.ok) {
    const fallback = `Błąd serwera (${response.status}).`;
    const data = await response.json().catch(() => null);
    throw new HttpError(response.status, typeof data?.detail === "string" ? data.detail : fallback);
  }
  return response;
}

const mutation = { "X-Song2Me-Request": "1" };
const emptyLyrics: LyricWord[] = [];
// A lost response needs a library check, never an unconditional cleanup.
const checkDeletePrefix = "song2me:check-delete:";

type DraftBackup = {
  projectId: string;
  name: string;
  lyrics?: { words: LyricWord[] };
  harmony?: Harmony;
  tabs: (RiffDraft & Bounds & { instrument: RiffInstrument; scope: "full" | "fragment"; fragmentId: string | null })[];
};

function downloadBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.download = name;
  anchor.href = url;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const tempoBusy = "Ustawianie tempa…";
const blockBusy = "Przygotowywanie ćwiczenia…";
const views = {
  studio: { crumb: "STUDIO", title: "Twoje studio" },
  projects: { crumb: "PROJEKTY", title: "Twoje projekty" },
  practice: { crumb: "ĆWICZENIA", title: "Przestrzeń do ćwiczeń" },
  setlist: { crumb: "SETLISTA", title: "Setlista" },
};

function App() {
  const [library, setProjects] = useState<Project[]>([]);
  const [deletedProjects, setDeletedProjects] = useState(() => new Set<string>());
  // A refresh started before deletion may still contain useful updates to other projects.
  const projects = useMemo(() => library.filter(project => !deletedProjects.has(project.id)), [library, deletedProjects]);
  const [projectsLoaded, setProjectsLoaded] = useState(false);
  const [draftLibrary, setDraftLibrary] = useState<{ ids: Set<string>; checking: boolean }>();
  const savedSetlists = useSetlists(request);
  const currentSetlist = savedSetlists.current;
  const setlist = currentSetlist.project_ids;
  const [active, setActive] = useState<Project | null>(null);
  const history = useMixHistory();
  const { mix, dirty } = history;
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const rhythm = mix?.rhythm ?? defaultRhythm;
  const [practiceExport, setPracticeExport] = useState(false);
  const [matchWavLevel, setMatchWavLevel] = useState(false);
  const [loop, setLoop] = useState(false);
  const [busy, setBusy] = useState("");
  const [pendingExport, setPendingExport] = useState<AbortController | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [view, setView] = useState<keyof typeof views>("studio");
  const [search, setSearch] = useState("");
  const [youtubeLink, setYoutubeLink] = useState("");
  const [youtubeImportLink, setYoutubeImportLink] = useState("");
  const [dragging, setDragging] = useState(false);
  const originalPlayer = useRef<HTMLAudioElement>(null);
  const [alternativeVocals, setAlternativeVocals] = useState(false);
  const [previewId, setPreviewId] = useState<string | null>(null);
  const metadataRequest = useRef(0);
  const [metadata, setMetadata] = useState<SongMetadata>(emptyMetadata);
  const [spotifyLink, setSpotifyLink] = useState("");
  const [recognitionChoices, setRecognitionChoices] = useState<SongMetadata[]>([]);
  const [loadingProject, setLoadingProject] = useState<{name: string; done: number; total: number; current: string} | null>(null);
  const [karaokeOpen, setKaraokeOpen] = useState(false);
  const [harmonyOpen, setHarmonyOpen] = useState(false);
  const [bookOpen, setBookOpen] = useState(false);
  const [concert, setConcert] = useState<Concert | null>(null);
  const [beats, setBeats] = useState(0);
  const [recordOpen, setRecordOpen] = useState(false);
  const [riffOpen, setRiffOpen] = useState(false);
  const [session, setSession] = useState<{ parts: Section[]; instrument: RiffInstrument | null } | null>(null);
  const closeSession = useCallback(() => setSession(null), []);
  const [coach, setCoach] = useState<{ instrument: RiffInstrument; notes: RiffNote[]; historyKey: string } | null>(null);
  const [selectedFragment, setSelectedFragment] = useState<Fragment | null>(null);
  const [exerciseVersion, setExerciseVersion] = useState(0);
  const [restoredExercise, setRestoredExercise] = useState<(ExerciseResume & { fragment: string; version: number }) | null>(null);
  const lyrics = useProjectDrafts(active?.id, lyricDrafts);
  const harmony = useProjectDrafts(active?.id, harmonyDrafts);
  const words = lyrics.value ?? active?.lyrics?.words ?? emptyLyrics;
  const [channelId, setChannelId] = useState<string | null>(null);
  const [notificationsEnabled, setNotificationsEnabled] = useState(false);
  const [notificationFeedback, setNotificationFeedback] = useState("");
  const previousProjects = useRef<Project[]>([]);
  const projectRequest = useRef<Map<string, LyricWord[]> | null>(null);
  const uncertainDeletes = useRef(new Map<string, string | null>());
  useEffect(() => {
    try {
      for (const key of Object.keys(localStorage)) {
        if (key.startsWith(checkDeletePrefix)) {
          uncertainDeletes.current.set(key.slice(checkDeletePrefix.length), localStorage.getItem(key));
        }
      }
    } catch { /* Without storage we can still retry while this tab is open. */ }
  }, []);
  const latestProjects = useRef(projects);
  useLayoutEffect(() => { latestProjects.current = projects; }, [projects]);
  const pendingLoad = useRef<{ id: string; controller: AbortController } | null>(null);
  const engine = useRef<Player | null>(null);
  const riffDrafts = useRef(new Map<string, LocalDraft<RiffDraft>>());
  const [draftBackups, setDraftBackups] = useState<DraftBackup[]>([]);
  const [draftSelection, setDraftSelection] = useState<RiffSelection>();
  const pendingPractice = useRef<AbortController | null>(null);
  const context = useRef<AudioContext | null>(null);
  const audienceWindow = useRef<Window | null>(null);
  const latestKaraoke = useRef({ words, active, mix, loop, loadingProject });
  latestKaraoke.current = { words, active, mix, loop, loadingProject };

  function saveSetlist(ids: string[]) {
    void action("Zapisywanie setlisty…", () => savedSetlists.write({ name: currentSetlist.name, project_ids: ids }, true));
  }

  useEffect(() => {
    if (!karaokeOpen || view !== "studio") engine.current?.stopPreview();
  }, [karaokeOpen, view]);

  useEffect(() => {
    if (view !== "studio") pendingPractice.current?.abort();
  }, [view]);

  useEffect(() => {
    if (!channelId) return;
    const channel = new BroadcastChannel(`song2me-karaoke-${channelId}`);
    const broadcast = () => {
      const { words, active, mix, loop, loadingProject } = latestKaraoke.current;
      const player = engine.current;
      if (!active || !player) {
        channel.postMessage({
          words: [], title: loadingProject?.name ?? "", loading: !!loadingProject,
          position: 0, playing: false, sentAt: Date.now(), duration: 0, loop: null,
        });
        return;
      }
      channel.postMessage({
        words, title: active.name, position: player.time, playing: player.playing,
        sentAt: Date.now() + player.playbackDelay * 1000, duration: player.duration, tempo: player.tempo,
        loop: loop && mix ? [mix.start, mix.end] : null,
        practice: player.practicePlayback,
      });
    };
    broadcast();
    const timer = window.setInterval(broadcast, 200);
    return () => { window.clearInterval(timer); channel.close(); };
  }, [channelId]);

  async function refresh() {
    // Keep the last confirmed rows focusable while polling, but pause downloads.
    setDraftLibrary(previous => previous && { ...previous, checking: true });
    const savedDuringRead = new Map<string, LyricWord[]>();
    const checkDeletions = [...uncertainDeletes.current];
    projectRequest.current = savedDuringRead;
    try {
      const data: Project[] = await (await request("/api/projects", { cache: "no-store" })).json();
      if (projectRequest.current !== savedDuringRead) return;
      const refreshed = data.map(project => {
        const words = savedDuringRead.get(project.id);
        return words ? { ...project, lyrics: { words } } : project;
      });
      setProjects(refreshed);
      setActive(current => {
        if (!current) return current;
        const latest = refreshed.find(project => project.id === current.id);
        if (!latest) return current;
        // Keep timing proposals and save confirmations tied to an unchanged
        // array. Local edits still take precedence over this saved version.
        const before = current.lyrics?.words ?? emptyLyrics;
        const after = latest.lyrics?.words ?? emptyLyrics;
        if (before === after || (before.length === after.length && before.every((word, i) =>
          word.text === after[i].text && word.line === after[i].line &&
          word.start === after[i].start && word.end === after[i].end))) return current;
        return { ...current, lyrics: latest.lyrics };
      });
      setProjectsLoaded(true);
      const ids = new Set(data.map(project => project.id));
      if (checkDeletions.length) {
        // Hide returning projects immediately. Show newly missing ones only after cleanup.
        setDraftLibrary(previous => previous && { ids: new Set([...previous.ids, ...ids]), checking: true });
      }
      // Only a successful library read started after a failed DELETE can
      // confirm that the server removed the project despite a lost response.
      for (const [id, snapshot] of checkDeletions) {
        if (uncertainDeletes.current.get(id) !== snapshot) continue;
        // A dropped connection can let this GET overtake the DELETE on the server.
        if (ids.has(id)) continue;
        await confirmDeletion(id, snapshot);
      }
      if (projectRequest.current === savedDuringRead) {
        setDraftLibrary(data.every(p => typeof p.id === "string" && p.id)
          ? { ids, checking: false } : undefined);
      }
      return data;
    } catch (problem) {
      if (projectRequest.current === savedDuringRead) {
        setDraftLibrary(undefined);
        throw problem;
      }
    } finally {
      if (projectRequest.current === savedDuringRead) projectRequest.current = null;
    }
  }

  async function toggleNotifications() {
    setNotificationFeedback("");
    if (notificationsEnabled) {
      setNotificationsEnabled(false);
      return;
    }
    if (!("Notification" in window)) {
      setNotificationFeedback("Ta przeglądarka nie obsługuje powiadomień z otwartej karty.");
      return;
    }
    try {
      const permission = await Notification.requestPermission();
      if (permission === "granted") setNotificationsEnabled(true);
      else setNotificationFeedback("Nie udzielono zgody na powiadomienia.");
    } catch {
      setNotificationFeedback("Nie udało się włączyć powiadomień.");
    }
  }

  useEffect(() => {
    const previous = previousProjects.current;
    previousProjects.current = projects;
    if (!notificationsEnabled || !document.hidden || Notification.permission !== "granted") return;

    function notify(project: Project, title: string, task: string) {
      const notice = new Notification(`Song2Me: ${title}`, {
        body: project.name, tag: `song2me-${project.id}-${task}`,
      });
      notice.onclick = () => {
        window.focus();
        notice.close();
        // A notification can outlive the render that created it.
        if (document.querySelector("dialog[open]")) return;
        engine.current?.pause();
        setPlaying(false);
        setPreviewId(project.id);
        setView("projects");
      };
    }

    try {
      for (const project of projects) {
        const before = previous.find(({ id }) => id === project.id);
        if (before?.status === "queued" || before?.status === "running") {
          if (project.audition) notify(project, "próbki wokalu są gotowe", "audition");
          if (project.status === "ready") notify(project, "ścieżki są gotowe", "separation");
          if (project.status === "failed") notify(project, "separacja nie powiodła się", "separation");
        }
        if (before?.refinement?.status === "queued" || before?.refinement?.status === "running") {
          if (project.refinement?.status === "ready") notify(project, "gitara i pianino są gotowe", "refinement");
          if (project.refinement?.status === "failed") notify(project, "dodatkowa separacja nie powiodła się", "refinement");
        }
      }
    } catch {
      setNotificationsEnabled(false);
      setNotificationFeedback("Ta przeglądarka nie może wyświetlić powiadomienia z otwartej karty.");
    }
  }, [projects, notificationsEnabled]);

  const processing = projects.some(({ status, refinement }) =>
    status === "queued" || status === "running" ||
    refinement?.status === "queued" || refinement?.status === "running");
  useEffect(() => {
    let disposed = false;
    let timer: number;
    const schedule = () => {
      window.clearTimeout(timer);
      if (!disposed && (!document.hidden || notificationsEnabled)) {
        timer = window.setTimeout(load, processing || notificationsEnabled ? 3000 : 30000);
      }
    };
    const load = async () => {
      try { await refresh(); }
      catch (problem) { if (!disposed && problem instanceof Error) setError(problem.message); }
      finally { schedule(); }
    };
    const visibility = () => {
      window.clearTimeout(timer);
      if (!document.hidden) void load();
      else schedule();
    };
    if (!projectsLoaded) void load();
    else schedule();
    document.addEventListener("visibilitychange", visibility);
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [projectsLoaded, processing, notificationsEnabled]);

  useEffect(() => {
    if (!playing) return;
    let frame = 0;
    function tick() {
      const player = engine.current;
      if (!player) return;
      if (player.riffRehearsalPhase === 4) {
        const end = latestKaraoke.current.mix?.end ?? player.time;
        player.stopPractice();
        player.pause(end);
        setTime(end);
        setPlaying(false);
        setMessage("Ćwiczenie zakończone.");
        return;
      }
      const position = player.time;
      if (concert) setBeats(player.remainingBeats);
      setTime(position);
      if (position >= player.duration) {
        player.pause();
        setPlaying(false);
      } else {
        frame = requestAnimationFrame(tick);
      }
    }
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, concert]);

  async function action(label: string, run: () => Promise<void>) {
    setBusy(label);
    setError("");
    setMessage("");
    try { await run(); }
    catch (problem) { setError(problem instanceof Error ? problem.message : "Operacja nie powiodła się."); }
    finally { setBusy(""); }
  }

  async function upload(file: File) {
    const response = await request("/api/projects", {
      method: "POST",
      headers: { ...mutation, "X-Filename": encodeURIComponent(file.name), "Content-Type": "application/octet-stream" },
      body: file,
    });
    await showImportedProject(response);
  }

  async function showImportedProject(response: Response) {
    const { id } = await response.json();
    setPreviewId(id);
    setView("projects");
    await refresh();
    setMessage("Utwór dodany. Odsłuchaj go i rozpocznij separację.");
  }

  async function importYouTube() {
    const response = await request("/api/projects/import-youtube", {
      method: "POST", headers: { ...mutation, "Content-Type": "application/json" },
      body: JSON.stringify({ url: youtubeImportLink.trim() }),
    });
    setYoutubeImportLink("");
    await showImportedProject(response);
  }

  function metadataAction(label: string, work: (current: () => boolean) => Promise<void>) {
    const token = ++metadataRequest.current;
    const current = () => token === metadataRequest.current;
    return action(label, async () => {
      try { await work(current); }
      catch (problem) { if (current()) throw problem; }
    });
  }

  async function fillFromYouTube(project: Project, current: () => boolean) {
    const skipFields = youtubeFields.filter((field) => metadata[field] !== (project.metadata?.[field] ?? ""));
    const response = await request(`/api/projects/${project.id}/metadata-from-youtube`, {
      method: "POST", headers: { ...mutation, "Content-Type": "application/json" },
      body: JSON.stringify({ url: youtubeLink.trim(), skip_fields: skipFields }),
    });
    const added = await response.json() as Partial<Pick<SongMetadata, typeof youtubeFields[number]>>;
    if (current()) {
      setMetadata(previous => ({ ...previous, ...added }));
      setRecognitionChoices([]);
    }
    await refresh();
    if (!current()) return;
    setMessage(Object.keys(added).length ? "Zapisano znalezione informacje z linku YouTube." : "Brak nowych informacji do uzupełnienia.");
  }

  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (!dirty && !lyrics.dirty && !harmony.dirty && !riffDrafts.current.size && !draftBackups.length) return;
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty, lyrics.dirty, harmony.dirty, draftBackups.length]);

  async function openBlock(block: PracticeBlock, current: Mix) {
    const { fragment, instrument, tempo } = block;
    const { semitones } = block.results[0];
    const player = engine.current!;
    if (!riffBuffer(player.buffers, instrument) || fragment.start < 0 ||
      fragment.end > player.duration || fragment.end - fragment.start < .05) {
      throw new Error("Ten fragment lub instrument nie jest już dostępny w projekcie.");
    }
    pendingPractice.current?.abort();
    const start = new AbortController();
    pendingPractice.current = start;
    setBusy(blockBusy);
    start.signal.onabort = () => setBusy("Anulowanie ćwiczenia…");
    let correction;
    try {
      correction = await player.prepareTempo(tempo, semitones);
    } catch (problem) {
      if (start.signal.aborted || engine.current !== player) return;
      throw problem;
    } finally {
      if (pendingPractice.current === start) pendingPractice.current = null;
    }
    if (start.signal.aborted || engine.current !== player) {
      correction?.node.port.close();
      return;
    }
    // The mixer is editable during preparation, but React may still show the previous project.
    const latest = latestKaraoke.current;
    const base = latest.active?.id === block.project && !latest.loadingProject ? latest.mix ?? current : current;
    const updated = { ...base, start: fragment.start, end: fragment.end };
    player.stopPractice();
    player.pause(fragment.start);
    player.semitones = semitones;
    player.setTempo(tempo, correction, updated, true);
    history.edit(updated);
    setLoop(true);
    player.play(fragment.start, updated, true, tempoAt(updated.rhythm ?? defaultRhythm, fragment.start));
    setPlaying(true);
    setTime(fragment.start);
    setSelectedFragment(fragment);
    setRestoredExercise(previous => ({ fragment: fragment.id, instrument, version: (previous?.version ?? 0) + 1,
      guide: false, tempo, muted: [], solo: [] }));
    setRiffOpen(true);
    requestAnimationFrame(() => document.querySelector<HTMLButtonElement>(".mixer-card .play-button")?.focus());
  }

  async function open(project: Project, target?: SetlistTarget | PracticeBlock | "groupA" | "all", nextConcert?: Concert) {
    const sameProject = active?.id === project.id;
    const expand = sameProject && groupAOnly && (target === "all" || typeof target === "object");
    if (!sameProject && dirty && !window.confirm("Miks ma niezapisane zmiany. Przejść do wybranego utworu?")) return;
    if (sameProject && !expand && project.refinement?.status === active?.refinement?.status) {
      if (target === "lyrics") setKaraokeOpen(true);
      setView("studio");
      if (typeof target === "object" && mix) await openBlock(target, mix);
      return;
    }
    engine.current?.pause();
    setPlaying(false);
    const controller = new AbortController();
    pendingLoad.current = { id: project.id, controller };
    const layout = projectTrackIds(project);
    const projectStems = target === "groupA" && canLoadGroupA(project) ? layout.filter(id => id.startsWith("a_")) : layout;
    setLoadingProject({ name: project.name, done: 0, total: projectStems.length, current: trackLabel(projectStems[0]) });
    try {
      const audio = context.current ??= new AudioContext({ sampleRate: 44100 });
      // Capture the deletion token before fetching fresh stems, never on a
      // background library refresh or when expanding a still-open mixer.
      await Promise.all([audio.resume(), !sameProject && rememberProjectGeneration(project.id)]);
      const buffers = await loadProjectStems(project.id, projectStems, audio,
        path => request(path, { signal: controller.signal, headers: { "X-Song2Me-Layout": String(layout.length) } }), {
          signal: controller.signal,
          unchanged: expand || (sameProject && project.refinement?.status === "ready") ? engine.current?.buffers : undefined,
          progress: (done, stem) => setLoadingProject({ name: project.name, done, total: projectStems.length, current: trackLabel(stem) }),
        });
      controller.signal.throwIfAborted();
      if (expand) {
        if (!engine.current || !mix) return;
        // Change buffers only after all additional tracks have been validated.
        engine.current.pause();
        engine.current.buffers = buffers;
        setTime(engine.current.time);
        setPlaying(false);
        setView("studio");
        if (typeof target === "object") return openBlock(target, mix);
        return;
      }
      const player = new Player(audio, buffers);
      const saved = sameProject ? latestKaraoke.current.mix : project.mix;
      let limiter = saved?.limiter;
      if (limiter) {
        try { await player.prepareLimiter(); }
        catch {
          limiter = false;
          setError("Nie udało się uruchomić limitera. Miks otwarto bez ograniczenia szczytów.");
        }
        controller.signal.throwIfAborted();
      }
      if (nextConcert) {
        await prepareStage(player, nextConcert, controller.signal);
        if (controller.signal.aborted) { player.dispose(); return; }
        setConcert(nextConcert);
        setBeats(0);
      }
      player.setRhythm(saved?.rhythm ?? defaultRhythm);
      if (!sameProject) {
        setPracticeExport(false);
        setMatchWavLevel(false);
      }
      engine.current?.dispose();
      engine.current = player;
      setLoop(false);
      setTime(0);
      setKaraokeOpen(target === "lyrics");
      setHarmonyOpen(false);
      setBookOpen(false);
      setRecordOpen(false);
      setRiffOpen(false);
      setSession(null);
      setCoach(null);
      setSelectedFragment(null);
      setDraftSelection(undefined);
      setRestoredExercise(null);
      const initialMix = {
        rhythm: saved?.rhythm,
        master: saved?.master,
        limiter,
        tracks: projectTracks({ ...project, mix: saved }, layout),
        start: Math.min(saved?.start ?? 0, player.duration),
        end: Math.min(saved?.end ?? player.duration, player.duration),
      };
      history.reset(initialMix, (sameProject && dirty) || limiter !== saved?.limiter);
      const latest = latestProjects.current.find(item => item.id === project.id);
      setActive(latest ? { ...project, lyrics: latest.lyrics } : project);
      setView("studio");
      if (typeof target === "object") return openBlock(target, initialMix);
    } catch (problem) {
      if (!controller.signal.aborted) throw problem;
    } finally {
      // Returning the exercise promise without awaiting it here ends loading as soon as the mixer is ready.
      pendingLoad.current = null;
      setLoadingProject(null);
    }
  }

  async function saveMix() {
    if (!active || !mix) return;
    await request(`/api/projects/${active.id}/mix`, {
      method: "PUT", headers: { ...mutation, "Content-Type": "application/json" }, body: JSON.stringify(mix),
    });
    setActive(current => current?.id === active.id ? { ...current, mix } : current);
    history.markSaved(mix);
    if (latestKaraoke.current.mix === mix) {
      setMessage("Zapisano ustawienia miksu.");
    } else {
      setMessage("Zapisano poprzednią wersję. Nowsze zmiany wymagają zapisu.");
    }
    await refresh();
  }

  const lyricsSaved = useCallback((id: string, saved: LyricWord[]) => {
    // A GET started before the PUT completed may still contain the old text.
    projectRequest.current?.set(id, saved);
    const update = (item: Project) => item.id === id ? { ...item, lyrics: { words: saved } } : item;
    setProjects(previous => previous.map(update));
    setActive(current => current && update(current));
  }, []);

  function updateLevels(updated: Mix) {
    history.edit(updated);
    engine.current?.update(updated);
  }

  async function changeLimiter(enabled: boolean) {
    const player = engine.current;
    if (!player) return;
    if (enabled) await player.prepareLimiter();
    const current = latestKaraoke.current.mix;
    if (player === engine.current && current) updateLevels({ ...current, limiter: enabled });
  }

  function stepMix(direction: -1 | 1) {
    const next = history.step(direction);
    if (!next || !mix) return;
    if (next.rhythm !== mix.rhythm) engine.current?.setRhythm(next.rhythm ?? defaultRhythm);
    if (next.start !== mix.start || next.end !== mix.end) applyLoop(loop, next);
    else engine.current?.update(next);
  }

  function trackChange(stem: TrackId, patch: Partial<Track>) {
    if (!mix) return;
    updateLevels({ ...mix, tracks: { ...mix.tracks, [stem]: { ...mix.tracks[stem]!, ...patch } } });
  }

  async function changeTempo(tempo: number) {
    const player = engine.current;
    if (!player || player.tempo === tempo) return;
    const correction = await player.prepareTempo(tempo);
    const { mix, loop } = latestKaraoke.current;
    if (engine.current !== player || !mix) {
      correction?.node.port.close();
      return;
    }
    player.setTempo(tempo, correction, mix, loop);
    setTime(player.time);
  }

  async function changeTransposition(semitones: number) {
    const player = engine.current;
    if (!player || player.semitones === semitones) return;
    const correction = await player.prepareTransposition(semitones);
    const { mix, loop } = latestKaraoke.current;
    if (engine.current !== player || !mix) {
      correction?.node.port.close();
      return;
    }
    player.setTransposition(semitones, correction, mix, loop);
    setTime(player.time);
  }

  const seek = useCallback((position: number, leaveLoop = false) => {
    if (!engine.current || !mix) return;
    const outside = leaveLoop && loop && (position < mix.start || position >= mix.end);
    if (outside) {
      pendingPractice.current?.abort();
      if (engine.current.practiceProgress) {
        engine.current.stopPractice();
        setPlaying(false);
      }
      setLoop(false);
    }
    engine.current.seek(position, mix, loop && !outside);
    setTime(engine.current.time);
  }, [mix, loop]);

  const setRiffGuide = useCallback((guide: RiffGuide | null) => engine.current?.setRiffGuide(guide), []);
  const previewVocal = useCallback((start: number, end: number, exact?: boolean) => {
    const player = engine.current;
    if (!player) return;
    player.previewVocal(start, end, exact);
    setPlaying(false);
    setTime(player.time);
  }, []);
  const rememberExercise = useCallback((project: string, fragment: string, settings: ExerciseResume) => {
    if (storeExercise(project, fragment, settings)) setExerciseVersion((version) => version + 1);
  }, []);

  async function resumeExercise(fragment: Fragment, settings: ExerciseResume) {
    if (groupAOnly) throw new Error("Wczytaj grupy B i C, aby przywrócić ustawienia ćwiczenia.");
    const player = engine.current;
    if (!player) return;
    pendingPractice.current?.abort();
    const resume = new AbortController();
    pendingPractice.current = resume;
    try {
      const correction = await player.prepareTempo(settings.tempo);
      const current = latestKaraoke.current.mix;
      if (resume.signal.aborted || engine.current !== player || !current) {
        correction?.node.port.close();
        return;
      }
      const tracks = { ...current.tracks };
      for (const id of Object.keys(tracks) as TrackId[]) {
        tracks[id] = { ...tracks[id]!, mute: settings.muted.includes(id), solo: settings.solo.includes(id) };
      }
      const updated = { ...current, tracks, start: fragment.start, end: fragment.end };
      player.pause(fragment.start);
      player.setTempo(settings.tempo, correction, updated, true);
      setPlaying(false);
      setTime(player.time);
      history.edit(updated);
      setLoop(true);
      setSelectedFragment(fragment);
      setRestoredExercise((previous) => ({ ...settings, fragment: fragment.id, version: (previous?.version ?? 0) + 1 }));
      setRiffOpen(true);
    } finally {
      if (pendingPractice.current === resume) pendingPractice.current = null;
    }
  }

  async function startPractice(settings: PracticeSettings, instrument?: RiffInstrument) {
    const player = engine.current;
    if (!player || !mix || mix.end - mix.start < 0.05) return;
    if (settings.targetPercent < settings.startPercent) {
      throw new Error("Tempo docelowe nie może być niższe od początkowego.");
    }
    pendingPractice.current?.abort();
    const start = new AbortController();
    pendingPractice.current = start;
    try {
      const correction = await player.preparePractice(settings);
      const current = latestKaraoke.current.mix;
      if (start.signal.aborted || engine.current !== player || !current ||
        current.start !== mix.start || current.end !== mix.end) {
        correction.node.port.close();
        return;
      }
      player.startPractice(settings, correction, current, instrument);
      setLoop(true);
      setPlaying(true);
      setTime(player.time);
    } finally {
      if (pendingPractice.current === start) pendingPractice.current = null;
    }
  }

  function stopPractice() {
    pendingPractice.current?.abort();
    const player = engine.current;
    if (!player) return;
    player.stopPractice();
    setTime(player.time);
    setPlaying(false);
  }

  function markBoundary(key: "start" | "end") {
    if (!mix) return;
    const value = rhythm.snap ? snapBar(time, rhythm, duration) : time;
    const next = { ...mix, [key]: value };
    if (value !== mix[key] && next.end - next.start >= 0.05) updateLoop(loop, next);
  }

  function updateLoop(enabled: boolean, updated: Mix, position?: number) {
    history.edit(updated);
    applyLoop(enabled, updated, position);
  }

  function applyLoop(enabled: boolean, updated: Mix, position?: number) {
    if (updated.rhythm !== mix?.rhythm) engine.current?.setRhythm(updated.rhythm ?? defaultRhythm);
    const shouldLoop = enabled && updated.end - updated.start >= 0.05;
    const changedBounds = updated.start !== mix?.start || updated.end !== mix?.end;
    const changed = !shouldLoop || changedBounds;
    if (changedBounds) setRestoredExercise(null);
    if (changed) pendingPractice.current?.abort();
    setLoop(shouldLoop);
    const player = engine.current;
    if (!player) return;
    if (player.practiceProgress && changed) {
      stopPractice();
      if (position != null) player.pause(position);
      setTime(player.time);
    } else if (player.practiceProgress) {
      if (position != null) player.seek(position, updated, shouldLoop);
      else player.update(updated);
    } else if (playing) player.play(position ?? player.time, updated, shouldLoop);
    else if (position != null) player?.pause(position);
    if (position != null) setTime(player.time);
  }

  function toggle() {
    const player = engine.current;
    if (!player || !mix) return;
    if (busy === blockBusy) pendingPractice.current?.abort();
    if (playing) player.pause();
    else player.play(time, mix, loop);
    setTime(player.time);
    setPlaying(player.playing);
  }

  function runExport(label: string, render: (signal: AbortSignal) => Promise<void>) {
    void action(label, async () => {
      const controller = new AbortController();
      setPendingExport(controller);
      try { await render(controller.signal); }
      catch (problem) {
        if (!controller.signal.aborted) throw problem;
        setMessage("Anulowano eksport.");
      } finally { setPendingExport(null); }
    });
  }

  async function download(signal: AbortSignal, fragment: boolean, offline = false) {
    if (!engine.current || !mix || !active) return;
    const { buffers, tempo, semitones } = engine.current;
    const blob = practiceExport || offline
      ? await exportPracticeWav(buffers, mix, fragment, tempo, semitones, matchWavLevel && !offline, signal)
      : await exportWav(buffers, mix, fragment, matchWavLevel, signal);
    signal.throwIfAborted();
    if (offline) {
      setPendingExport(null);
      await savePractice(active.id, active.name, blob, words, mix.start, mix.end, tempo, semitones);
      setMessage("Miks zapisany na tym urządzeniu. Otwórz Ćwiczenia offline.");
      return;
    }
    const suffix = practiceExport ? `-${Math.round(tempo * 100)}pct-${semitones}st` : "";
    downloadBlob(blob, `${active.name.replace(/\.[^.]+$/, "")}-${fragment ? "fragment" : "podklad"}${suffix}.wav`);
  }

  function changeRhythm(value: Rhythm) {
    const current = latestKaraoke.current.mix;
    if (!current) return;
    if (value.click !== rhythm.click || (value.click && (value.anchor !== rhythm.anchor ||
        value.bpm !== rhythm.bpm || value.beats !== rhythm.beats || value.changes !== rhythm.changes)))
      engine.current?.setRhythm(value);
    history.edit({ ...current, rhythm: value });
  }

  const [failedCleanups, setFailedCleanups] = useState<string[]>([]);
  const activeDeleted = !!active && deletedProjects.has(active.id);

  function finishDeleteCheck(id: string) {
    uncertainDeletes.current.delete(id);
    try { localStorage.removeItem(checkDeletePrefix + id); } catch { /* Rechecking is safe. */ }
  }

  function projectDeleted(id: string) {
    if (pendingLoad.current?.id === id) pendingLoad.current.controller.abort();
    finishDeleteCheck(id);
    setDeletedProjects(previous => new Set(previous).add(id));
    setPreviewId(current => current === id ? null : current);
    // A late deletion can close a restored project. Keep edits that have no
    // durable version available for download independently of the editor.
    const words = lyrics.removeProject(id);
    const chords = harmony.removeProject(id);
    const tabs: DraftBackup["tabs"] = [];
    for (const [key, draft] of riffDrafts.current) {
      const [project, start, end, instrument, fragment] = JSON.parse(key);
      if (project !== id) continue;
      if (!draft.key) tabs.push({
        ...draft.value, start, end, instrument, scope: fragment === "full" ? "full" : "fragment",
        fragmentId: fragment === "full" ? null : fragment,
      });
      riffDrafts.current.delete(key);
    }
    if (words || chords || tabs.length) {
      const name = latestProjects.current.find(project => project.id === id)?.name ?? id;
      const backup = { projectId: id, name, lyrics: words && { words }, harmony: chords, tabs };
      setDraftBackups(items => items.some(item => item.projectId === id) ? items : [...items, backup]);
    }
    clearResults(id);
  }

  async function confirmDeletion(id: string, snapshot: string | null) {
    projectDeleted(id);
    if (!clearProjectDrafts(id, snapshot)) setError("Nie udało się usunąć szkiców z pamięci przeglądarki.");
    await cleanupRecordings(id);
  }

  async function cleanupRecordings(id: string) {
    // Only the tab performing cleanup may remove shared settings. A stale
    // editor can discover a deletion after the project has been restored.
    try { localStorage.removeItem(studioKey(id)); } catch { /* Local storage is optional. */ }
    try {
      await clearTakes(id);
      setFailedCleanups(items => items.filter(item => item !== id));
    } catch {
      setFailedCleanups(items => items.includes(id) ? items : [...items, id]);
    }
  }

  useEffect(() => {
    for (const id of pendingTakeCleanups()) void cleanupRecordings(id);
    return onProjectDeleted(projectDeleted, cleanupRecordings);
  }, []);

  function closeProject() {
    pendingPractice.current?.abort();
    engine.current?.dispose();
    engine.current = null;
    setConcert(null);
    setCoach(null);
    setSession(null);
    setPlaying(false);
    setActive(null);
  }

  // Reset after unmounting the mixer so React's previous render also
  // releases its references to the decoded audio before another project opens.
  useLayoutEffect(() => {
    if (!active && mix) history.reset(null);
  }, [active, mix]);

  useEffect(() => {
    // Let the recording panel offer an unsaved WAV before releasing the project.
    if (activeDeleted && !recordOpen) closeProject();
  }, [activeDeleted, recordOpen]);

  async function remove(project: Project) {
    if (!window.confirm(`Usunąć projekt „${project.name}”?`)) return;
    const snapshot = snapshotProjectDrafts(project.id);
    try {
      await request(`/api/projects/${project.id}`, { method: "DELETE", headers: mutation });
    } catch (problem) {
      // These responses explicitly reject the operation before mark_deleting.
      if (problem instanceof HttpError && [401, 403, 409].includes(problem.status)) throw problem;
      uncertainDeletes.current.set(project.id, snapshot);
      const key = checkDeletePrefix + project.id;
      try { localStorage.setItem(key, snapshot ?? "1"); }
      catch {
        // The small legacy marker may still fit. It permits a library recheck
        // after reload without guessing which drafts belonged to this DELETE.
        try { localStorage.setItem(key, "1"); } catch { /* Keep the in-memory check. */ }
      }
      const current = await refresh().catch(() => undefined);
      if (!current || current.some(item => item.id === project.id)) throw problem;
      return;
    }
    await confirmDeletion(project.id, snapshot);
    await refresh();
  }

  const duration = engine.current?.duration ?? 0;
  const percent = (value: number) => duration ? `${Math.max(0, Math.min(100, value / duration * 100))}%` : "0%";
  const projectList = projects.filter((project) => project.name.toLocaleLowerCase().includes(search.toLocaleLowerCase()));
  const preview = projects.find((project) => project.id === previewId);
  useLayoutEffect(() => {
    metadataRequest.current++;
    setAlternativeVocals(false);
    setMetadata({ ...emptyMetadata, ...preview?.metadata });
    setRecognitionChoices([]);
    setSpotifyLink("");
    setYoutubeLink("");
  }, [preview?.id]);
  const projectStems = Object.keys(engine.current?.buffers ?? {}) as TrackId[];
  const groupAOnly = active?.stem_count === 16 && projectStems.length === 4;
  const downloadStems = groupAOnly ? projectTrackIds(active) : projectStems;
  const uploadControl = <label className={`upload ${dragging ? "dragging" : ""}`}
    onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
    onDragLeave={() => setDragging(false)}
    onDrop={(event) => { event.preventDefault(); setDragging(false); const file = event.dataTransfer.files[0]; if (file && !busy) void action("Wysyłanie utworu…", () => upload(file)); }}>
    <span className="upload-icon">↑</span><strong>Dodaj utwór</strong>
    <small>Wybierz plik lub przeciągnij go tutaj</small>
    <small>MP3, WAV, FLAC, M4A · do 10 min i 100 MiB</small>
    <input type="file" accept=".mp3,.wav,.flac,.m4a" disabled={!!busy}
      onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ""; if (file) void action("Wysyłanie utworu…", () => upload(file)); }} />
  </label>;
  const list = <ul className="projects">{projectList.map((project) => <li key={project.id} className={active?.id === project.id ? "selected" : ""}>
    <span className="project-icon">♫</span><div className="project-copy">
      <strong title={project.name}>{project.name}</strong>
      {project.metadata?.title && <small>{[project.metadata.artist, project.metadata.title].filter(Boolean).join(" — ")}</small>}
      <small className={project.status === "failed" ? "error" : ""}><span className={`status-dot ${project.status}`} />{project.error || (project.status === "running" && project.progress ? `Separacja — przebieg ${project.progress}/3` : status[project.status as keyof typeof status] || project.status)}</small>
      {project.status === "ready" && project.stem_count === 16 && <>
        <small>16 ścieżek może zająć ponad 3 GiB pamięci przy 10 minutach nagrania.</small>
        {active?.id !== project.id && canLoadGroupA(project) && <button className="project-open" disabled={!!busy}
          onClick={() => void action("Wczytywanie grupy A…", () => open(project, "groupA"))}>Otwórz tylko A</button>}
      </>}
      {project.status === "running" && project.stem_count !== 16 &&
        <SeparationStatus progress={project.separation_progress} label="Postęp separacji" />}
      {project.refinement?.status === "queued" && <small>Dodatkowa separacja jest w kolejce.</small>}
      {project.refinement?.status === "running" && <>
        <small>Wydzielanie gitary i pianina</small>
        <SeparationStatus progress={project.refinement.progress} label="Postęp dodatkowej separacji" />
      </>}
    </div>
    {project.status === "ready" && <button className="project-open" disabled={!!busy || active?.id === project.id} onClick={() => void action("Wczytywanie ścieżek…", () => open(project))}>{active?.id === project.id ? "Otwarto" : "Otwórz"}</button>}
    {["uploaded", "ready", "failed"].includes(project.status) && <button className="project-open" disabled={!!busy} onClick={() => { setPreviewId(project.id); setView("projects"); }}>Oryginał</button>}
    {project.status !== "running" && <button className="quiet" aria-label={`Usuń ${project.name}`} disabled={!!busy} onClick={() => void action("Usuwanie…", () => remove(project))}>×</button>}
  </li>)}</ul>;
  const readyProjects = projects.filter(({ status }) => status === "ready");
  const projectsById = new Map(projects.map((project) => [project.id, project]));
  const setlistEntries = setlist.map((id) => {
    const project = projectsById.get(id);
    return {
      id, name: project?.name ?? "Usunięty lub niedostępny utwór", status: project?.status ?? null,
      mixSaved: !!project?.mix, lyricsSaved: !!project?.lyrics?.words.length,
    };
  });
  const setlistProjects = setlistEntries.filter(({ status }) => status === "ready");
  const setlistPosition = setlistProjects.findIndex(({ id }) => id === active?.id);
  const nextProject = setlistPosition >= 0 ? setlistProjects[setlistPosition + 1] : undefined;

  async function prepareStage(player: Player, sound: Sound, signal?: AbortSignal) {
    if (player.tempo === sound.tempo && player.semitones === sound.semitones) return;
    const correction = await player.prepareTempo(sound.tempo, sound.semitones);
    if (signal?.aborted || !mix) { correction?.node.port.close(); return; }
    player.semitones = sound.semitones;
    player.setTempo(sound.tempo, correction, mix, false);
  }

  function enterStage() {
    const player = engine.current;
    if (!active || !player || busy || player.practiceProgress) return;
    player.pause();
    setTime(player.time);
    setPlaying(false);
    const sound = readSound(active.id, player.tempo, player.semitones);
    void action(tempoBusy, async () => {
      await prepareStage(player, sound);
      if (engine.current !== player) return;
      setLoop(false);
      setBeats(0);
      setConcert({ ...sound, auto: false, count: true, size: 36, autoplay: false });
    });
  }

  function stageToggle() {
    const player = engine.current;
    if (busy || !player || !mix || !concert) return;
    if (player.playing) player.pause();
    else {
      const start = player.time >= player.duration ? 0 : player.time;
      player.play(start, mix, false, concert.count && start === 0 ? rhythm.bpm : null);
    }
    setBeats(0);
    setPlaying(player.playing);
    setTime(player.time);
  }

  function moveStage(direction: number, autoplay: boolean) {
    if (!concert || busy || setlistPosition < 0) return;
    const entry = setlistProjects[setlistPosition + direction];
    const project = entry && projectsById.get(entry.id);
    if (!project) return;
    void action(`Wczytywanie: ${project.name}`, () => open(project, undefined,
      { ...concert, ...readSound(project.id), autoplay }));
  }

  function downloadSetlist(matchLevel: boolean) {
    const songs = setlist.flatMap((id) => {
      const project = projectsById.get(id);
      return project?.status === "ready" ? [project] : [];
    });
    if (busy || !songs.length) return;
    runExport("Przygotowywanie paczki ZIP…", async signal => {
      const { exportSetlist } = await import("./setlistExport");
      const name = currentSetlist.name.replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_").replace(/[. ]+$/, "");
      const archive = await exportSetlist(songs, request, setBusy, matchLevel, signal);
      signal.throwIfAborted();
      downloadBlob(archive, `song2me-${name || "setlista"}.zip`);
      const skipped = setlist.length - songs.length;
      setMessage(`Paczka ZIP gotowa. Utwory: ${songs.length}.${skipped ? ` Pominięte pozycje bez gotowych ścieżek: ${skipped}.` : ""}`);
    });
  }

  function openFromSetlist(id: string, target?: SetlistTarget) {
    const project = projectsById.get(id);
    if (!project || busy) return;
    if (target === "source") {
      engine.current?.pause();
      setPlaying(false);
      setPreviewId(id);
      setView("projects");
      return;
    }
    if (project.status !== "ready") return;
    void action("Wczytywanie ścieżek…", () => open(project, target));
  }

  return <div className="app-shell">
    {pendingExport && <div className="export-progress">
      <span>{busy}</span>
      <button onClick={() => pendingExport.abort()}>Anuluj eksport</button>
    </div>}
    {loadingProject && <div className="loading-backdrop">
      <section className="loading-card" role="status" aria-live="polite">
        <span className="loading-spinner" aria-hidden="true" />
        <h2>Wczytywanie projektu</h2>
        <p className="loading-name">{loadingProject.name}</p>
        <p>Pobieranie i przygotowywanie ścieżek do odtwarzania.</p>
        <progress aria-label="Wczytywanie ścieżek" max={loadingProject.total} value={loadingProject.done} />
        <div className="loading-detail"><span>{loadingProject.current}</span><strong>{loadingProject.done} z {loadingProject.total} ścieżek · {Math.round(loadingProject.done / loadingProject.total * 100)}%</strong></div>
        <small>Większe pliki mogą wczytywać się dłużej. Nie zamykaj karty.</small>
        <button type="button" onClick={() => pendingLoad.current?.controller.abort()}>Anuluj wczytywanie</button>
      </section>
    </div>}
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark">∿</span><span>song<span className="brand-accent">2</span>me<small>TWOJE STUDIO ĆWICZEŃ</small></span></div>
      <div className="sidebar-label">PRZESTRZEŃ ROBOCZA</div>
      <nav aria-label="Nawigacja główna" className="navigation">
        <button aria-current={view === "studio" ? "page" : undefined} onClick={() => setView("studio")}><span aria-hidden="true">▦</span> Studio</button>
         <button aria-current={view === "projects" ? "page" : undefined} onClick={() => { engine.current?.pause(); setPlaying(false); setView("projects"); }}><span aria-hidden="true">▤</span> Projekty <small aria-hidden="true">{projects.length}</small></button>
         <button aria-current={view === "setlist" ? "page" : undefined} onClick={() => setView("setlist")}><span aria-hidden="true">♫</span> Setlista</button>
        <button aria-current={view === "practice" ? "page" : undefined} onClick={() => setView("practice")}><span aria-hidden="true">◈</span> Ćwiczenia</button>
        <button onClick={() => location.assign("/offline.html")}><span aria-hidden="true">↓</span> Offline</button>
      </nav>
      <div className="side-bottom"><span className="online-dot" /> Prywatne studio <small>Twoja muzyka, Twoje tempo.</small></div>
    </aside>
    <main className="main-content">
      <header className="topbar"><div><span className="breadcrumbs">SONG2ME <span>/</span> {views[view].crumb}</span><h1>{views[view].title}</h1></div>
        <button className="top-add" onClick={() => { engine.current?.pause(); setPlaying(false); setView("projects"); }}>＋ <span>Dodaj utwór</span></button></header>
      {failedCleanups.length > 0 && <p role="alert" className="error">
        Nie udało się usunąć lokalnych nagrań. Zamknij pozostałe karty Song2Me i spróbuj ponownie.{" "}
        <button disabled={!!busy} onClick={() => void action("Usuwanie…", async () => {
          for (const id of failedCleanups) await cleanupRecordings(id);
        })}>Ponów usuwanie nagrań</button>
      </p>}
      {draftBackups.map(copy => <div key={copy.projectId} role="alert" className="karaoke-word-timing">
        <span className="draft-preview">
          <strong>Usunięto projekt „{copy.name}”. Niezapisane szkice są tylko w tej karcie.</strong>{" "}
          Przed jej zamknięciem lub odświeżeniem pobierz plik JSON na urządzenie.
          Zawartość: {[copy.lyrics && "tekst karaoke", copy.harmony && "akordy",
            copy.tabs.length > 0 && `tabulatury (${copy.tabs.length})`].filter(Boolean).join(", ")}.
        </span>
        <button type="button" onClick={() => downloadBlob(new Blob([JSON.stringify(copy, null, 2)],
          { type: "application/json" }), `song2me-szkice-${copy.projectId}.json`)}>Pobierz szkice (JSON)</button>
        <button type="button" onClick={() => {
          if (window.confirm(`Odrzucić niezapisane szkice projektu „${copy.name}”? Nie będzie można ich ponownie pobrać z tej karty.`))
            setDraftBackups(items => items.filter(item => item !== copy));
        }}>Odrzuć szkice z tej karty</button>
      </div>)}
      {view === "studio" && <section className="studio-view">
        <div className="studio-heading"><div><div className="section-kicker"><span className="online-dot" /> MIKSER ŚCIEŻEK</div><h2>{active ? active.name.replace(/\.[^.]+$/, "") : "Miejsce na Twoją muzykę"}</h2><p>{active ? "Dostosuj ścieżki i ćwicz we własnym rytmie." : "Dodaj utwór, rozdziel ścieżki i przygotuj własny podkład."}</p></div>
          {active && <div className="save-state"><span className={dirty ? "unsaved-dot" : "online-dot"} />{dirty ? "Niezapisane zmiany" : active.mix ? "Ustawienia zapisane" : "Ustawienia domyślne"}</div>}</div>
        {!active || !mix || !engine.current ? <div className="empty-studio">
          <div className="empty-art" aria-hidden="true"><span>♪</span><i /><i /><i /><i /><i /><i /><i /><i /><i /></div>
          <h3>Wszystko zaczyna się od utworu</h3><p>Wybierz gotowy projekt lub dodaj własny plik. Przygotujemy ścieżki do Twojej następnej próby.</p>
          <button className="primary" onClick={() => setView("projects")}>Przejdź do projektów <span>→</span></button>
          {projects.some((project) => project.status === "ready") && <div className="quick-projects"><div className="section-label">GOTOWE DO ODTWORZENIA</div>{list}</div>}
        </div> : <>
          <div className="mixer-card" onPointerDownCapture={(event) => {
            if (event.target instanceof HTMLInputElement && event.target.type === "range") {
              event.target.setPointerCapture(event.pointerId);
              history.beginDrag();
            }
          }} onLostPointerCapture={history.endDrag} onPointerCancel={history.endDrag} onPointerUpCapture={history.endDrag}>
            <div className="mixer-top"><div><span className="section-label">AKTYWNY PROJEKT</span><strong>{active.name}</strong></div><div className="mixer-meta"><span>{projectStems.length} ŚCIEŻKI</span>{active.model === "demucs_6s" && <span>HTDemucs 6s</span>}<span>WAV · 44.1 kHz</span><button onClick={() => { engine.current?.pause(); setPlaying(false); setPreviewId(active.id); setView("projects"); }}>Oryginał</button></div></div>
            {busy === blockBusy && <div className="comparison-load">
              <span>{busy}</span>
              <button type="button" onClick={() => pendingPractice.current?.abort()}>Anuluj przygotowanie ćwiczenia</button>
            </div>}
            {groupAOnly ? <div className="comparison-load">
              <span>Grupa A · 4 z 16 ścieżek. Do nagrywania i ćwiczeń z gitarą wczytaj pozostałe grupy
                (około {Math.ceil(duration * 44100 * 8 * 12 / 1024 ** 2)} MiB).</span>
              <button disabled={!!busy || !!engine.current.practiceProgress}
                onClick={() => void action("Wczytywanie grup B i C…", () => open(active, "all"))}>Wczytaj grupy B i C</button>
            </div> : active.stem_count === 16 && <div aria-label="Grupy porównania">
              {(["a", "b", "c"] as Group[]).map((g) => <div key={g}>{groupNames[g]}</div>)}
              <p>Łącz ścieżki z różnych grup przyciskami M i S.</p>
            </div>}
            <div className="timeline-header"><span>ŚCIEŻKI / GŁOŚNOŚĆ</span><div className="timeline-ruler"><span>0:00</span><span>{formatTime(duration / 4)}</span><span>{formatTime(duration / 2)}</span><span>{formatTime(duration * 3 / 4)}</span><span>{formatTime(duration)}</span></div></div>
            <div className="tracks">{projectStems.map((stem, index) => <div className={`track ${mix.tracks[stem]!.mute ? "is-muted" : ""}`} key={stem}>
              <div className="track-controls"><div className="track-name"><span className="track-number">{String(index + 1).padStart(2, "0")}</span><span className="track-color" style={{ background: colors[baseStem(stem)] }} /><label htmlFor={`gain-${stem}`}>{trackLabel(stem)}</label></div>
                <div className="track-buttons"><button aria-pressed={mix.tracks[stem]!.mute} aria-label={`Wycisz: ${trackLabel(stem)}`} onClick={() => trackChange(stem, { mute: !mix.tracks[stem]!.mute })}>M</button><button aria-pressed={mix.tracks[stem]!.solo} aria-label={`Solo: ${trackLabel(stem)}`} onClick={() => trackChange(stem, { solo: !mix.tracks[stem]!.solo })}>S</button></div>
                <div className="gain"><input id={`gain-${stem}`} type="range" min="0" max="1" step="0.01" value={mix.tracks[stem]!.gain} aria-valuetext={`${Math.round(mix.tracks[stem]!.gain * 100)} procent`} onChange={(event) => trackChange(stem, { gain: Number(event.target.value) })} /><output>{Math.round(mix.tracks[stem]!.gain * 100)}%</output></div>
                <div className="pan-control">
                  <span>L</span>
                  <input aria-label={`Panorama: ${trackLabel(stem)}`} type="range" min="-1" max="1" step="0.01"
                    value={mix.tracks[stem]!.pan ?? 0} aria-valuetext={panLabel(mix.tracks[stem]!.pan)}
                    onChange={(event) => trackChange(stem, { pan: Number(event.target.value) })} />
                  <span>P</span>
                  <button type="button" aria-label={`Wyśrodkuj panoramę: ${trackLabel(stem)}`} title="Wyśrodkuj panoramę"
                    disabled={!mix.tracks[stem]!.pan} onClick={() => trackChange(stem, { pan: 0 })}>
                    {panLabel(mix.tracks[stem]!.pan)}
                  </button>
                </div></div>
              <div className="wave-area" onClick={(event) => { const rect = event.currentTarget.getBoundingClientRect(); seek(Math.max(0, Math.min(duration, (event.clientX - rect.left) / rect.width * duration))); }}>
                {rhythm.grid && <BeatGrid rhythm={rhythm} duration={duration} />}
                <div className="loop-region" style={{ left: percent(mix.start), width: percent(mix.end - mix.start), opacity: loop ? 1 : 0.35 }} />
                <Waveform buffer={engine.current!.buffers[stem]!} color={colors[baseStem(stem)]} /><div className="playhead" style={{ left: percent(time) }} />
              </div></div>)}</div>
            <div className="mix-monitor">
              <button type="button" aria-label="Cofnij zmianę miksu" disabled={!history.canUndo || !!busy} onClick={() => stepMix(-1)}>↶ Cofnij</button>
              <button type="button" aria-label="Ponów zmianę miksu" disabled={!history.canRedo || !!busy} onClick={() => stepMix(1)}>↷ Ponów</button>
              <StereoMeter player={engine.current} playing={playing} />
              <span>0 dBFS</span>
            </div>
            <div className="master-level">
              <label htmlFor="master-gain">Głośność miksu</label>
              <input id="master-gain" type="range" min="0" max="1" step="0.01" value={mix.master ?? 1}
                aria-valuetext={`${Math.round((mix.master ?? 1) * 100)} procent`}
                onChange={(event) => updateLevels({ ...mix, master: Number(event.target.value) })} />
              <output htmlFor="master-gain">{Math.round((mix.master ?? 1) * 100)}%</output>
              <button type="button" aria-label="Przywróć głośność miksu" disabled={(mix.master ?? 1) === 1}
                onClick={() => updateLevels({ ...mix, master: 1 })}>↺ 100%</button>
            </div>
            <MixEffectsPanel key={`effects-${active.id}`} mix={mix} stems={projectStems} label={trackLabel} busy={!!busy}
              onEq={(id, eq) => trackChange(id, { eq })}
              onLimit={enabled => void action("Ustawianie limitera…", () => changeLimiter(enabled))} />
            <div className="transport"><button className="play-button" disabled={!playing && busy === tempoBusy} onClick={toggle} aria-label={playing ? "Pauza" : "Odtwórz"}>{playing ? "Ⅱ" : "▶"}</button><div className="time-display"><strong>{formatTime(time)}</strong><span> / {formatTime(duration)}</span></div>
              <input aria-label="Pozycja odtwarzania" aria-valuetext={`${formatTime(time)} z ${formatTime(duration)}`} type="range" min="0" max={duration} step="0.01" value={time} onChange={(event) => seek(Number(event.target.value))} />
              <div className="loop"><span className="loop-label">PĘTLA</span>
                <button onClick={() => markBoundary("start")}>A <strong>{formatTime(mix.start)}</strong></button>
                <button onClick={() => markBoundary("end")}>B <strong>{formatTime(mix.end)}</strong></button>
                <button aria-pressed={loop} disabled={mix.end - mix.start < 0.05} onClick={() => updateLoop(!loop, mix)}>↻ <span>A–B</span></button>
              </div></div>
           </div>
           <div className="practice-tempo">
             <label htmlFor="practice-tempo">Tempo ćwiczeń</label>
              <select id="practice-tempo" value={engine.current.practiceProgress ? "" : engine.current.tempo}
                disabled={!!busy || !!engine.current.practiceProgress}
               onChange={(event) => {
                 const tempo = Number(event.target.value);
                 void action(tempoBusy, () => changeTempo(tempo));
               }}>
                {engine.current.practiceProgress && <option value="">Drabinka tempa</option>}
                <option value="1">100% (oryginalne)</option>
               <option value="0.9">90%</option>
               <option value="0.75">75%</option>
               <option value="0.6">60%</option>
             </select>
              <label>Transpozycja odsłuchu <select aria-label="Transpozycja odsłuchu" value={engine.current.semitones}
                disabled={!!busy || engine.current.practiceProgress?.countingIn}
                onChange={(event) => {
                  const semitones = Number(event.target.value);
                  void action(tempoBusy, () => changeTransposition(semitones));
                }}>
                {Array.from({ length: 13 }, (_, index) => index - 6).map((value) =>
                  <option value={value} key={value}>{value === 0 ? "0 (oryginalna)" : `${value > 0 ? "+" : ""}${value}`}</option>)}
              </select> półtonów</label>
              <label><input type="checkbox" checked={practiceExport} disabled={!!busy}
                onChange={(event) => setPracticeExport(event.target.checked)} /> Eksportuj z tempem i tonacją odsłuchu</label>
              {practiceExport && <small>Zmiana tempa lub tonacji przy eksporcie WAV wymaga dodatkowej pamięci. Przy długim utworze możesz pobrać fragment A–B.</small>}
              <label><input type="checkbox" checked={matchWavLevel} disabled={!!busy}
                onChange={(event) => setMatchWavLevel(event.target.checked)} /> Wyrównaj głośność pobieranego miksu WAV</label>
              {matchWavLevel && <small>Cel −18 dBFS RMS, szczyty do −1 dBFS. Dotyczy całego miksu i fragmentu A–B.</small>}
              <small>{practiceExport ? "WAV: stałe tempo z chwili rozpoczęcia eksportu, bez metronomu i przewodnika nutowego." :
                "Eksport WAV zachowuje oryginalne tempo i tonację"}</small>
            </div>
            <RhythmPanel key={`rhythm-${active.id}`} player={engine.current} time={time} rhythm={rhythm} onChange={changeRhythm} />
            <PracticePanel key={`practice-${active.id}`} disabled={!!busy || mix.end - mix.start < 0.05}
              progress={engine.current.practiceProgress} stop={stopPractice}
              start={(settings) => void action(tempoBusy, () => startPractice(settings))} />
           <div className="under-mixer"><div className="tip"><span>✦</span><p><strong>Skup się na swojej partii</strong><br />Wycisz ścieżkę przyciskiem M lub odsłuchaj ją osobno przez S.</p></div>
            <div className="actions"><button disabled={!!busy} onClick={() => void action("Zapisywanie…", saveMix)}>Zapisz miks</button>
              <button disabled={!!busy || mix.end - mix.start < 0.05} onClick={() => runExport("Eksport fragmentu…", signal => download(signal, true))}>Pobierz A–B</button>
              <button className="primary" disabled={!!busy} onClick={() => runExport("Eksport WAV…", signal => download(signal, false))}>↓ Pobierz cały miks</button></div></div>
            <details className="stem-downloads">
              <summary>Pobierz osobne ścieżki · {downloadStems.length} WAV</summary>
              <p>Pełne ścieżki stereo 44,1 kHz po separacji. Zachowują oryginalne tempo, tonację i poziomy sprzed miksowania.</p>
              <div>
                <a className="stem-archive" href={`/api/projects/${active.id}/stems.zip?layout=${downloadStems.length}`}
                  download={`${active.name.replace(/\.[^.]+$/, "")}-sciezki.zip`}>↓ Wszystkie w ZIP</a>
                {downloadStems.map((stem) => <a key={stem} href={`/api/projects/${active.id}/stems/${stem}?layout=${downloadStems.length}`}
                  download={`${active.name.replace(/\.[^.]+$/, "")}-${stem}.wav`} aria-label={`Pobierz WAV · ${trackLabel(stem)}`}>
                  <span style={{ background: colors[baseStem(stem)] }} />{trackLabel(stem)}
                </a>)}
              </div>
            </details>
            <div className="offline-save">
              <button disabled={!!busy} onClick={() => runExport("Zapisywanie na urządzeniu…", signal => download(signal, false, true))}>Zapisz do ćwiczeń offline</button>
              <small>Zapisuje cały miks, tempo, tonację, tekst i A–B w tej przeglądarce. Zastępuje poprzednią kopię utworu. Dostęp bez logowania na tym urządzeniu.</small>
            </div>
          {active.stem_count === 4 && (() => {
            const latest = projects.find((project) => project.id === active.id) ?? active;
            const state = latest.refinement?.status ?? "none";
             return <div id="refinement">
              {(state === "none" || state === "failed") && <button disabled={!!busy} onClick={() => void action("Dodawanie do kolejki…", async () => {
                await request(`/api/projects/${active.id}/refinement`, { method: "POST", headers: mutation });
                setProjects((items) => items.map((item) => item.id === active.id ? { ...item, refinement: { status: "queued", error: null } } : item));
              })}>Wydziel gitarę i pianino</button>}
              {state === "queued" && <p role="status">Dodatkowa separacja jest w kolejce.</p>}
              {state === "running" && <>
                <p role="status">Trwa wydzielanie gitary i pianina.</p>
                <SeparationStatus progress={latest.refinement?.progress} label="Postęp dodatkowej separacji" />
              </>}
              {state === "failed" && <p role="alert">{latest.refinement?.error || "Dodatkowa separacja nie powiodła się."}</p>}
              {state === "ready" && active.refinement?.status !== "ready" && <button disabled={!!busy} onClick={() => void action("Wczytywanie ścieżek…", () => open(latest))}>Wczytaj gitarę i pianino</button>}
            </div>;
          })()}
           {setlistPosition >= 0 && <div className="setlist-controls">
             <span>Setlista: {setlistPosition + 1} / {setlistProjects.length}</span>
             {nextProject ? <>
               <span>Kolejny utwór: {nextProject.name}</span>
               <button type="button" disabled={!!busy} onClick={() => openFromSetlist(nextProject.id)}>Następny</button>
             </> : <span>Ostatni utwór</span>}
           </div>}
            <button type="button" onClick={() => setHarmonyOpen(!harmonyOpen)} aria-expanded={harmonyOpen}>Tonacja i akordy</button>
             <button type="button" onClick={() => setBookOpen(!bookOpen)} aria-expanded={bookOpen}>Śpiewnik</button>
             <button type="button" disabled={!!busy || !!engine.current.practiceProgress} onClick={enterStage}>Tryb sceniczny</button>
             <button type="button" disabled={!!busy || groupAOnly || !!engine.current.practiceProgress} onClick={() => {
               engine.current?.pause();
               setPlaying(false);
               setRecordOpen(true);
             }}>Nagraj partię</button>
             <button disabled={!!busy} onClick={() => {
               if (dirty && !window.confirm("Miks ma niezapisane zmiany. Zamknąć projekt bez zapisu miksu?")) return;
               closeProject();
               setMessage("");
             }}>Zamknij projekt</button>
             {recordOpen && context.current && <RecordingPanel key={`record-${active.id}`} project={active.id} deleted={activeDeleted} context={context.current}
                onDeleted={projectDeleted} buffers={engine.current.buffers} mix={mix} duration={duration} tempo={engine.current.tempo}
                practice={async ({ start, end }, take) => {
                  const player = engine.current!;
                  const correction = await player.prepareTempo(take.tempo, take.semitones);
                  if (engine.current !== player) {
                    correction?.node.port.close();
                    return;
                  }
                  player.semitones = take.semitones;
                  player.setTempo(take.tempo, correction, mix, false);
                  updateLoop(true, { ...mix, start, end }, start);
                }}
               semitones={engine.current.semitones} loop={loop} close={() => setRecordOpen(false)} download={downloadBlob} />}
             {(harmonyOpen || bookOpen || concert) && <HarmonyPanel key={`harmony-${active.id}`} projectId={active.id} buffers={engine.current.buffers} edits={harmony}
               stage={concert ? {
                 project: active.id, title: active.name.replace(/\.[^.]+$/, ""), words, playing, concert, beats: playing ? beats : 0, busy, error,
                 position: setlistPosition < 0 ? "" : `${setlistPosition + 1}/${setlistProjects.length}`,
                 previous: setlistProjects[setlistPosition - 1]?.name, next: nextProject?.name,
                 move: moveStage, toggle: stageToggle,
                 cancel: loadingProject ? () => pendingLoad.current?.controller.abort() : undefined,
                 update: settings => {
                   if (settings.tempo === concert.tempo && settings.semitones === concert.semitones) setConcert(settings);
                   else void action(tempoBusy, async () => {
                     await prepareStage(engine.current!, settings);
                     setConcert(settings);
                   });
                 },
                 exit: () => {
                   engine.current?.pause();
                   setTime(engine.current?.time ?? 0);
                   setPlaying(false);
                   setConcert(null);
                   if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
                 },
               } : undefined}
               editorOpen={harmonyOpen} book={bookOpen ? {
                  tempo: engine.current.tempo, rhythm, guitarTrack: riffBuffer(engine.current.buffers, "guitar"),
                  title: active.name.replace(/\.[^.]+$/, ""), words, playing, toggle, download: downloadBlob,
                  recordingOpen: recordOpen || !!concert || !!coach || !!session,
                  disabled: !playing && busy === tempoBusy,
                  listen: position => {
                    const player = engine.current!;
                    const inside = loop && position >= mix.start && position < mix.end;
                    player.stopPractice();
                    if (!inside) setLoop(false);
                    player.play(inside ? Math.max(mix.start, position - .5) : Math.max(0, position - .5), mix, inside);
                    setPlaying(true);
                  },
               } : undefined}
               duration={duration} time={time} semitones={engine.current.semitones} seek={seek} request={request} />}
            <button type="button" onClick={() => setKaraokeOpen(!karaokeOpen)} aria-expanded={karaokeOpen}>Karaoke</button>
           {karaokeOpen && <KaraokePanel key={`karaoke-${active.id}`} projectId={active.id} words={words} edits={lyrics} onSaved={lyricsSaved} request={request}
              vocals={engine.current.buffers.vocals ?? engine.current.buffers.a_vocals}
             duration={duration} startVocalTiming={() => {
               const player = engine.current;
               if (!player) throw new Error("Otwórz utwór w mikserze.");
               const timing = player.startVocalTiming();
               setPlaying(false);
               setTime(player.time);
               return timing;
             }} previewVocal={previewVocal} openDisplay={() => {
             if (audienceWindow.current && !audienceWindow.current.closed) {
               audienceWindow.current.focus();
               return;
             }
             const id = crypto.randomUUID();
             const popup = window.open(`/?karaoke-display=${encodeURIComponent(id)}`, "_blank");
             if (!popup) { setError("Przeglądarka zablokowała okno karaoke. Zezwól na wyskakujące okna."); return; }
             audienceWindow.current = popup;
             setChannelId(id);
          }} />}
            <MixPresets key={`mix-${active.id}`} projectId={active.id} mix={mix} busy={!!busy} request={request}
              onSelect={(saved) => {
                if (Object.keys(saved.tracks).some((track) => !projectStems.includes(track as TrackId))) {
                  setError(groupAOnly ? "Wczytaj grupy B i C, aby użyć tego wariantu." : "Wariant wymaga dodatkowych ścieżek. Wczytaj ponownie projekt.");
                  return;
                }
                if (dirty && !window.confirm("Miks ma niezapisane zmiany. Wczytać zapisany wariant?")) return;
                const player = engine.current;
                void action("Wczytywanie miksu…", async () => {
                  if (saved.limiter) await player?.prepareLimiter();
                  if (!player || player !== engine.current) return;
                  updateLoop(loop, {
                    rhythm: saved.rhythm,
                    master: saved.master,
                    limiter: saved.limiter,
                    tracks: projectTracks({ ...active, mix: saved }, projectStems),
                    start: Math.min(saved.start, duration),
                    end: Math.min(saved.end, duration),
                  });
                });
              }} />
             {session && context.current && <SongPractice key={`session-${active.id}`} {...session} projectId={active.id}
               title={active.name} context={context.current} buffers={engine.current.buffers} mix={mix} words={words}
               bpm={rhythm.bpm} tempo={engine.current.tempo} semitones={engine.current.semitones}
               close={closeSession} request={request} />}
             <SavedFragments key={`fragments-${active.id}`} projectId={active.id} bounds={{ start: mix.start, end: mix.end }}
              startSession={busy || engine.current.practiceProgress ? undefined : (parts, instrument) => {
                engine.current!.pause();
                setTime(engine.current!.time);
                setPlaying(false);
                setSession({ parts, instrument });
              }}
              buffers={engine.current.buffers} rhythm={rhythm} onSection={({ start, end }) => {
                setSelectedFragment(null);
                setDraftSelection(undefined);
                updateLoop(true, { ...mix, start, end }, start);
              }}
              duration={duration} request={request} formatTime={formatTime}
              exerciseVersion={exerciseVersion} resumeBusy={!!busy}
              onResume={(fragment, settings) => void action("Wczytywanie ćwiczenia…", () => resumeExercise(fragment, settings))}
              onSaved={(fragment) => {
                const current = latestKaraoke.current.mix;
                if (!current || current.start !== fragment.start || current.end !== fragment.end) return;
                // A recovered part and its unnamed counterpart stay separate. The other
                // instrument can still start a new draft at the same A–B.
                const recovered = draftSelection?.source && draftSelection.start === current.start &&
                  draftSelection.end === current.end ? draftSelection : undefined;
                if (recovered && (!recovered.editing || recovered.editing === recovered.instrument)) return;
                for (const instrument of ["guitar", "bass"] as const) {
                  if (instrument === recovered?.instrument) continue;
                  const key = riffDraftKey(active.id, fragment, instrument, null);
                  const draft = riffDrafts.current.get(key);
                  if (draft) {
                    const scope = riffScope(active.id, fragment, instrument, fragment.id);
                    riffDrafts.current.set(riffDraftKey(active.id, fragment, instrument, fragment.id),
                      writeDraft(scope, draft.value, draft));
                    riffDrafts.current.delete(key);
                  }
                }
                setSelectedFragment((selected) => selected?.start === fragment.start && selected.end === fragment.end
                  ? selected : fragment);
              }}
               onDeleted={(id) => {
                 clearResults(active.id, id);
                 setSelectedFragment((fragment) => fragment?.id === id ? null : fragment);
               }}
              onSelect={(fragment) => {
                pendingPractice.current?.abort();
                setRestoredExercise(null);
                setDraftSelection(undefined);
                setSelectedFragment(fragment);
                updateLoop(true, { ...mix, start: fragment.start, end: fragment.end }, fragment.start);
              }} />
              <button type="button" aria-expanded={riffOpen} onClick={() => {
                if (riffOpen) setRestoredExercise(null);
                setRiffOpen(!riffOpen);
              }}>Nuty i tabulatura</button>
             {coach && context.current && view === "studio" && <RiffCoach {...coach} context={context.current}
               buffers={engine.current.buffers} mix={mix} tempo={engine.current.tempo} semitones={engine.current.semitones}
               close={() => setCoach(null)} />}
             {riffOpen && (() => {
                const fragmentId = selectedFragment?.start === mix.start && selectedFragment.end === mix.end
                  ? selectedFragment.id : null;
                const restored = restoredExercise?.fragment === fragmentId ? restoredExercise : null;
                return <RiffPanel key={`riff-${active.id}-${fragmentId}-${mix.start}-${mix.end}-${restored?.version ?? 0}`}
                  projectId={active.id} fragmentId={fragmentId} canRefine={active.stem_count === 4}
                  bounds={mix} position={time} looping={loop} buffers={engine.current!.buffers} drafts={riffDrafts.current}
                  duration={duration} draftRange={draftSelection?.start === mix.start && draftSelection.end === mix.end
                    ? draftSelection : undefined}
                  selectDraftRange={range => {
                    const { start, end } = range;
                    const next = start === mix.start && end === mix.end ? mix : { ...mix, start, end };
                    setSelectedFragment(null);
                    setDraftSelection(range);
                    if (next !== mix) updateLoop(loop, next, start);
                  }}
                  exercisePlaying={playing} exerciseTempo={engine.current!.exerciseTempo} exerciseTracks={mix.tracks}
                  restoredExercise={restored} rememberExercise={rememberExercise}
                   request={request} seek={seek} readPlayhead={() => engine.current?.time ?? mix.start}
                   setGuide={setRiffGuide}
                   learning={!loop || busy || engine.current!.practiceProgress ? undefined : {
                     title: selectedFragment?.name ?? active.name, words, tempo: engine.current!.tempo,
                     semitones: engine.current!.semitones, playing, toggle,
                     pause: () => { engine.current!.pause(); setPlaying(false); setTime(engine.current!.time); },
                     restart: count => {
                       engine.current!.play(mix.start, mix, true, count ? tempoAt(rhythm, mix.start) : null);
                       setTime(mix.start);
                       setPlaying(true);
                     },
                   }}
                   openCoach={busy || engine.current!.practiceProgress ? undefined : (instrument, notes) => {
                     engine.current?.pause();
                     setPlaying(false);
                     setCoach({ instrument, notes, historyKey: resultKey(active.id, fragmentId, instrument, mix.start, mix.end) });
                   }}
                   rehearsalPhase={engine.current!.riffRehearsalPhase}
                   ladderTempo={engine.current!.practiceProgress?.tempo}
                   startRehearsal={(instrument, ladder) => {
                     const player = engine.current;
                     if (!player || !loop || busy) return;
                     if (ladder) return void action(tempoBusy, () => startPractice(riffLadder, instrument));
                     pendingPractice.current?.abort();
                     setMessage("");
                     player.startRiffRehearsal(mix, instrument);
                     setTime(player.time);
                     setPlaying(player.playing);
                   }}
                  download={downloadBlob} listen={(instrument, note) => {
                   const player = engine.current;
                   if (!player) return;
                   player.previewRiff(instrument, note.time, note.time + note.duration);
                   setPlaying(false);
                   setTime(player.time);
                 }} listenPitch={(pitch) => {
                   const player = engine.current;
                   if (!player) return;
                   player.previewRiffPitch(pitch);
                   setPlaying(false);
                   setTime(player.time);
                 }} />;
             })()}
        </>}
       </section>}
       {view === "setlist" && (savedSetlists.error
         ? <div><p role="alert">{savedSetlists.error}</p><button onClick={savedSetlists.retry}>Spróbuj ponownie</button></div>
         : projectsLoaded && savedSetlists.lists
         ? <Setlist key={currentSetlist.id} entries={setlistEntries} activeId={active?.id} busy={!!busy}
            lists={savedSetlists.lists} current={currentSetlist} onSelect={savedSetlists.select}
            onSaveList={(name, mode) => void action("Zapisywanie setlisty…", () => savedSetlists.write({
              name, project_ids: mode === "new" ? [] : setlist,
            }, mode === "rename"))}
           available={readyProjects.filter(({ id }) => !setlist.includes(id))} onChange={saveSetlist}
           onOpen={openFromSetlist} onExport={downloadSetlist} />
        : <p role="status">Wczytywanie projektów…</p>)}
      {view === "projects" && <section className="projects-view"><div className="page-intro"><span className="section-kicker">TWOJA BIBLIOTEKA</span><h2>Każda próba zaczyna się tutaj.</h2><p>Dodaj utwór, a przygotujemy ścieżki do Twojego miksu.</p></div>
          {draftLibrary && <MissingProjectDrafts {...draftLibrary} download={downloadBlob} />}
          <div className="library-grid"><div>{uploadControl}
            <form className="upload-note" onSubmit={(event) => {
              event.preventDefault();
              if (!busy && youtubeImportLink.trim()) void action("Pobieranie MP3 z YouTube…", importYouTube);
            }}>
              <label>Link do importu z YouTube <input type="url" required maxLength={2048} value={youtubeImportLink}
                placeholder="https://youtu.be/…" onChange={(event) => setYoutubeImportLink(event.target.value)} /></label>
              <button disabled={!!busy || !youtubeImportLink.trim()}>Importuj MP3</button>
              <p>Jeden film do 10 minut. Link trafia do Samplecut, a MP3 zapisuje się w bibliotece.</p>
            </form>
            <div role="status" className="feedback">{busy || message}</div>{error && <p role="alert" className="error">{error}</p>}
          {preview && <section className="preview-original"><span className="section-label">ORYGINALNY UTWÓR</span><h3>{preview.name}</h3>
              <audio key={preview.id} ref={originalPlayer} controls preload="metadata" src={`/api/projects/${preview.id}/original`}>Twoja przeglądarka nie obsługuje odtwarzania tego pliku.</audio>
              {/\.mp3$/i.test(preview.name) && <a href={`/api/projects/${preview.id}/original`} download={preview.name}>Pobierz MP3</a>}
            <p>Jeśli przeglądarka nie odtwarza tego formatu, spróbuj pliku MP3 lub WAV.</p>
            <fieldset><legend>Informacje o utworze</legend>
              {preview.has_cover && <img src={`/api/projects/${preview.id}/cover`} alt="Okładka albumu z pliku" style={{ maxWidth: 160, maxHeight: 160 }} />}
              {/^https:\/\/(?:i\.scdn\.co|[a-z0-9-]+\.mzstatic\.com)\//i.test(metadata.cover_url) && <div>
                <img src={metadata.cover_url} alt="Okładka z serwisu muzycznego" referrerPolicy="no-referrer" style={{ maxWidth: 160, maxHeight: 160 }} />
                {metadata.spotify_id && <a href={`https://open.spotify.com/track/${encodeURIComponent(metadata.spotify_id)}`} target="_blank" rel="noreferrer">Otwórz w Spotify</a>}
              </div>}
              {([["title", "Tytuł"], ["artist", "Wykonawca"], ["album", "Album"], ["release_date", "Data wydania"], ["genres", "Gatunek"], ["label", "Wytwórnia"], ["isrc", "ISRC"]] as const).map(([field, label]) =>
                 <label key={field}>{label}<input value={metadata[field]} disabled={!!busy} maxLength={field === "release_date" || field === "isrc" ? 64 : 255} onChange={(event) => setMetadata({ ...metadata, [field]: event.target.value })} /></label>)}
               <form onSubmit={(event) => {
                 event.preventDefault();
                 if (!busy && youtubeLink.trim()) void metadataAction("Wyszukiwanie informacji z YouTube…", current => fillFromYouTube(preview, current));
               }}>
                 <label>Link z YouTube<input type="url" required maxLength={2048} value={youtubeLink}
                   placeholder="https://youtu.be/…" onChange={(event) => setYoutubeLink(event.target.value)} /></label>
                 <button type="submit" disabled={!!busy || !youtubeLink.trim()}>Uzupełnij z linku YouTube</button>
               </form>
               <small>Zapisuje znalezione informacje w pustych polach. Do wyszukiwania używa linku i tekstu.</small>
              <button disabled={!!busy} onClick={() => void metadataAction("Rozpoznawanie utworu…", async current => {
                const found = await (await request(`/api/projects/${preview.id}/recognize`, { method: "POST", headers: mutation })).json() as SongMetadata | { candidates: SongMetadata[] };
                if (!current()) return;
                if ("candidates" in found) {
                  setRecognitionChoices(found.candidates);
                  setMessage("Wyniki różnią się — wybierz właściwe wykonanie.");
                } else {
                  setRecognitionChoices([]);
                  setMetadata({ ...emptyMetadata, ...found });
                  setMessage("Sprawdź rozpoznane dane i zapisz informacje.");
                }
              })}>Rozpoznaj utwór</button>
              <small>Rozpoznanie wyśle do ACRCloud do trzech 10-sekundowych fragmentów nagrania; każde zapytanie może zużyć limit usługi.</small>
              <label>Link Spotify<input type="url" maxLength={2048} value={spotifyLink} onChange={(event) => setSpotifyLink(event.target.value)} placeholder="https://open.spotify.com/track/…" /></label>
              <button type="button" disabled={!!busy || !spotifyLink.trim()} onClick={() => void metadataAction("Pobieranie danych…", async current => {
                const found = await (await request(`/api/projects/${preview.id}/metadata-from-spotify`, {
                  method: "POST", headers: { ...mutation, "Content-Type": "application/json" },
                  body: JSON.stringify({ url: spotifyLink.trim() }),
                })).json() as SongMetadata;
                if (!current()) return;
                setMetadata({ ...emptyMetadata, ...found });
                setRecognitionChoices([]);
                setMessage("Sprawdź dane z linku i zapisz informacje.");
              })}>Uzupełnij z linku Spotify</button>
              <small>Wysyłany jest link do ACRCloud, bez nagrania. Nowe dane zastąpią zawartość formularza dopiero po pobraniu.</small>
              {recognitionChoices.length > 0 && <div>
                <p>Wybierz właściwe wykonanie:</p>
                 {recognitionChoices.map((choice, index) => <button key={index} type="button" disabled={!!busy} onClick={() => {
                  setMetadata({ ...emptyMetadata, ...choice });
                  setRecognitionChoices([]);
                  setMessage("Sprawdź rozpoznane dane i zapisz informacje.");
                }}>{choice.artist} — {choice.title}</button>)}
              </div>}
              <button disabled={!!busy} onClick={() => void metadataAction("Zapisywanie informacji…", async current => {
                await request(`/api/projects/${preview.id}/metadata`, { method: "PUT", headers: { ...mutation, "Content-Type": "application/json" }, body: JSON.stringify(metadata) });
                await refresh();
                if (current()) setMessage("Zapisano informacje o utworze.");
              })}>Zapisz informacje</button>
            </fieldset>
            {preview.model === "audition" && ["queued", "running"].includes(preview.status) &&
              <p role="status">{preview.status === "queued" ? "Porównanie wokalu czeka w kolejce." : "Trwa przygotowanie dwóch próbek wokalu…"}</p>}
            {["uploaded", "failed"].includes(preview.status) && <>
              <p>Demucs rozdzieli wokal, bas, perkusję i pozostałe instrumenty. Te same ścieżki wykorzystasz do karaoke.</p>
              {preview.audition ? <VocalComparison key={preview.id} project={preview.id} info={preview.audition}
                alternative={alternativeVocals} select={setAlternativeVocals} original={originalPlayer} formatTime={formatTime} />
                : <>
                  <button disabled={!!busy} onClick={() => void action("Zlecanie porównania…", async () => {
                    await request(`/api/projects/${preview.id}/separate`, { method: "POST",
                      headers: { ...mutation, "Content-Type": "application/json" },
                      body: JSON.stringify({ stem_count: 4, model: "audition" }) });
                    await refresh();
                  })}>Porównaj modele wokalu</button>
                  <p>Aplikacja poszuka fragmentu ze śpiewem (do 12 s) i porówna oba modele. Możesz pominąć odsłuch i od razu rozdzielić utwór.</p>
              <label className="vocal-model"><input type="checkbox" disabled={!!busy}
                checked={alternativeVocals} onChange={event => setAlternativeVocals(event.target.checked)} />
                Alternatywna separacja wokalu (HTDemucs 6s)</label></>}
              <p>HTDemucs 6s może lepiej oddzielić głos od podkładu. Zmienia też brzmienie basu i perkusji.
                Gitara i pianino pozostają w „Pozostałych”.</p>
              <button className="primary" disabled={!!busy} onClick={() => void action("Dodawanie do kolejki…", async () => {
                await request(`/api/projects/${preview.id}/separate`, { method: "POST", headers: { ...mutation, "Content-Type": "application/json" }, body: JSON.stringify({ stem_count: 4, model: alternativeVocals ? "demucs_6s" : "demucs" }) });
                setAlternativeVocals(false); await refresh(); setMessage("Utwór został dodany do kolejki separacji.");
              })}>Rozdziel ścieżki</button></>}
            {preview.status === "ready" && <button disabled={!!busy} onClick={() => void action("Wczytywanie ścieżek…", () => open(preview))}>Otwórz mikser</button>}
          </section>}
          <div className="upload-note"><strong>Twoje pliki są prywatne</strong><p>Przetwarzanie odbywa się na Twoim serwerze. W danej chwili rozdzielany jest jeden utwór.</p></div>
          <div className="upload-note"><strong>Powiadomienia o separacji</strong>
            <p>Otrzymasz alert o wyniku, gdy ta karta jest otwarta w tle.</p>
            <button type="button" onClick={() => void toggleNotifications()}>
              {notificationsEnabled ? "Wyłącz powiadomienia" : "Włącz powiadomienia"}
            </button>
            {notificationFeedback && <p role="status">{notificationFeedback}</p>}
          </div></div>
          <div className="library-card"><div className="library-heading"><div><span className="section-label">BIBLIOTEKA</span><h3>Ostatnie projekty <span>{projects.length}</span></h3></div><label className="search"><span>⌕</span><input aria-label="Szukaj projektów" placeholder="Szukaj utworu" value={search} onChange={(event) => setSearch(event.target.value)} /></label></div>
          {projectList.length ? list : <div className="library-empty">{projects.length ? "Nie znaleziono pasujących projektów." : "Nie masz jeszcze żadnych projektów. Dodaj pierwszy utwór."}</div>}</div></div></section>}
       {view === "practice" && <section className="practice-view"><div className="page-intro"><span className="section-kicker">ĆWICZ PO SWOJEMU</span><h2>Więcej miejsca na Twój rozwój.</h2><p>Przygotuj podkład z własnych akordów albo otwórz utwór w mikserze i przećwicz wybraną partię.</p></div>
         <DailyPractice projects={projects} request={request} start={block => {
           const project = projectsById.get(block.project);
           if (project && !busy) void action("Wczytywanie ćwiczenia…", () => open(project, block));
         }} />
         <BackingPanel download={downloadBlob} />
         <div className="preview-grid"><article className="preview-card feature-preview"><div className="preview-visual tempo-visual"><span>60%</span><strong>75%</strong><span>90%</span></div><h3>Tempo bez zmiany tonacji</h3><p>Ustaw pętlę A–B i otwórz drabinkę tempa w mikserze.</p></article>
           <article className="preview-card"><div className="preview-visual marker-visual"><span>0:42 — 1:08 <strong>Refren</strong></span><span>1:34 — 1:48 <strong>Przejście</strong></span></div><h3>Zapisane pętle i markery</h3><p>Zachowuj fragmenty i wracaj do nich podczas kolejnej próby.</p></article>
          <article className="preview-card"><span className="preview-badge">W planach</span><div className="preview-visual modes-visual"><span>♪<small>Bas</small></span><span>♬<small>Wokal</small></span><span>◉<small>Perkusja</small></span></div><h3>Tryby ćwiczeń</h3><p>Ćwicz bas, zaśpiewaj z podkładem lub zagraj z perkusją.</p></article>
          <article className="preview-card"><span className="preview-badge">W planach</span><div className="preview-visual record-visual"><span>●</span><i>▂▃▅▆▃▂▅▇▅▃▂▅▆▃▂▅</i><small>PRZYKŁAD</small></div><h3>Nagraj własną partię</h3><p>Porównaj swoją grę lub śpiew z oryginalną ścieżką.</p></article>
           <article className="preview-card"><div className="preview-visual lyrics-visual"><span>Am &nbsp;&nbsp;&nbsp; F &nbsp;&nbsp;&nbsp; C &nbsp;&nbsp;&nbsp; G</span><i>Tekst zsynchronizowany z muzyką</i><i>Akordy zawsze pod ręką</i></div><h3>Tekst i akordy</h3><p>Śledź tekst oraz akordy razem z odtwarzanym utworem.</p></article></div>
      </section>}
      {view !== "projects" && <div className="global-feedback"><p role="status" className="feedback">{busy || message}</p>{error && <p role="alert" className="error">{error}</p>}</div>}
      <footer className="footer"><span>SONG2ME <span> / </span> TWOJA PRZESTRZEŃ DO ĆWICZEŃ</span><span>Stworzone z myślą o muzyce ♫</span></footer>
    </main>
  </div>;
}

function panLabel(pan = 0) {
  return pan === 0 ? "Środek" : `${pan < 0 ? "L" : "P"} ${Math.round(Math.abs(pan) * 100)}`;
}

const displayId = new URLSearchParams(location.search).get("karaoke-display");
createRoot(document.getElementById("root")!).render(displayId ? <KaraokeDisplay channelId={displayId} /> : <App/>);
