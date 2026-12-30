import { SessionGate, SessionMenu, apiFetch } from "./Session";
import { InstrumentVersions, type Versions, versionQuery } from "./InstrumentVersions";
import { PianoPanel } from "./PianoPanel";
import { useCallback, useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from "react";
import { AudioLines, BookOpen, Download, FolderOpen, Guitar, Headphones, ListMusic, Mic, Music,
  Plus, Presentation, Redo2, Save, Search, SkipForward, SlidersHorizontal, Trash2, Undo2, Upload, WifiOff, X } from "lucide-react";
import { IconButton } from "./IconButton";
import { Transport, formatTime } from "./Transport";
import { StudioTabs, tabId, type StudioTab } from "./StudioTabs";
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
import "./studio.css";

type SongMetadata = { title: string; artist: string; album: string; release_date: string; cover_url: string; genres: string; label: string; isrc: string; spotify_id: string; acr_id: string };
const emptyMetadata: SongMetadata = { title: "", artist: "", album: "", release_date: "", cover_url: "", genres: "", label: "", isrc: "", spotify_id: "", acr_id: "" };
type SeparationProgress = { phase: "loading" | "separating" | "saving"; percent: number | null; elapsed_seconds: number; remaining_seconds: number | null };
type Project = { id: string; name: string; status: string; error: string | null; mix: Mix | null; model?: string; audition?: Audition | null; stem_count?: number; progress?: number | null; metadata?: SongMetadata | null; has_cover?: boolean; lyrics?: { words: LyricWord[] } | null; separation_progress?: SeparationProgress | null; refinement?: { status: string; error: string | null; progress?: SeparationProgress | null; versions?: Versions } };
type Group = "a" | "b" | "c";
const groupNames: Record<Group, string> = { a: "A · 4 z oryginału", b: "B · 6 z oryginału", c: "C · 6 z pozostałych" };
const labels = { vocals: "Wokal", instrumental: "Podkład", bass: "Bas", drums: "Perkusja", guitar: "Gitara", piano: "Pianino", other: "Pozostałe" };
const colors = { vocals: "#eeaa7d", instrumental: "#86d9bd", bass: "#78d8ae", drums: "#e1c66c", guitar: "#75bce9", piano: "#f29bb3", other: "#b1a3f0" };
const baseStem = (id: TrackId) => id.includes("_") ? id.slice(2) as Stem : id as Stem;
const trackLabel = (id: TrackId) => id.includes("_") ? `${id[0].toUpperCase()} · ${labels[baseStem(id)]}` : labels[baseStem(id)];
const status = { uploaded: "Do odsłuchu", queued: "W kolejce", running: "Separacja w toku", ready: "Gotowy", failed: "Błąd" };
const youtubeFields = ["title", "artist", "album", "release_date"] as const;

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
  const response = await apiFetch(path, init);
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
const metadataLookup = {
  recognize: "Rozpoznawanie utworu…",
  spotify: "Pobieranie danych…",
  youtube: "Wyszukiwanie informacji z YouTube…",
};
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
  const [tab, setTab] = useState<StudioTab>("Miks");
  const [textTool, setTextTool] = useState<"karaoke" | "book" | null>(null);
  const [notationTool, setNotationTool] = useState<"riff" | "harmony" | "piano" | null>(null);
  const karaokeOpen = textTool === "karaoke";
  const bookOpen = textTool === "book";
  const harmonyOpen = notationTool === "harmony";
  const riffOpen = notationTool === "riff";
  const shell = useRef<HTMLDivElement>(null);
  const returnTo = useRef<HTMLButtonElement | null>(null);
  const nextFocus = useRef<"play" | "refinement" | null>(null);
  const loadingDialog = useRef<HTMLDialogElement>(null);
  const [concert, setConcert] = useState<Concert | null>(null);
  const [beats, setBeats] = useState(0);
  const [recordOpen, setRecordOpen] = useState(false);
  const [session, setSession] = useState<{ parts: Section[]; instrument: RiffInstrument | null } | null>(null);
  const closeSession = useCallback(() => setSession(null), []);
  const [coach, setCoach] = useState<{ instrument: RiffInstrument; notes: RiffNote[]; historyKey: string } | null>(null);
  const textVisible = tab === "Tekst" && !loadingProject && !concert && !recordOpen && !coach && !session;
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

  function chooseTab(next: StudioTab) {
    if (next === "Tekst" && !textTool) setTextTool("karaoke");
    if (next === "Nuty" && !notationTool) setNotationTool("riff");
    setTab(next);
  }

  function openNotation() {
    setNotationTool("riff");
    setTab("Nuty");
  }

  useLayoutEffect(() => {
    shell.current?.scrollTo(0, 0);
    window.scrollTo(0, 0);
    if (view === "studio" && active && !concert) document.getElementById(tabId(tab))?.focus({ preventScroll: true });
  }, [view, active?.id, tab]);

  // An audio promise may resolve before React commits the new tab. Focus
  // the destination only after the new controls and their labels are ready.
  useLayoutEffect(() => {
    if (nextFocus.current === "play") {
      document.querySelector<HTMLButtonElement>(".transport .play-button")?.focus();
    } else if (nextFocus.current === "refinement") {
      const section = document.getElementById("refinement");
      (section?.querySelector<HTMLButtonElement>("button:enabled") ?? section)?.focus();
    }
    nextFocus.current = null;
  }, [tab, restoredExercise]);

  useLayoutEffect(() => {
    if (recordOpen || concert || !returnTo.current) return;
    returnTo.current.focus();
    returnTo.current = null;
  }, [recordOpen, concert]);

  const showLoad = !!loadingProject && !concert;
  useLayoutEffect(() => {
    if (!showLoad) return;
    const node = loadingDialog.current!;
    node.showModal();
    return () => node.close();
  }, [showLoad]);

  function saveSetlist(ids: string[]) {
    void action("Zapisywanie setlisty…", () => savedSetlists.write({ name: currentSetlist.name, project_ids: ids }, true));
  }

  useEffect(() => {
    if (!karaokeOpen || view !== "studio" || tab !== "Tekst") engine.current?.stopPreview();
  }, [karaokeOpen, view, tab]);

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

  // A notification can outlive the render that created it.
  const openNotification = useEffectEvent((id: string) => {
    if (busy || document.querySelector("dialog[open]")) return;
    engine.current?.pause();
    setPlaying(false);
    setPreviewId(id);
    setView("projects");
  });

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
        openNotification(project.id);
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
    refinement?.status === "queued" || refinement?.status === "running" ||
    refinement?.versions?.status === "queued" || refinement?.versions?.status === "running");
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
    nextFocus.current = "play";
    openNotation();
  }

  async function open(project: Project, target?: SetlistTarget | PracticeBlock | "groupA" | "all", nextConcert?: Concert) {
    const sameProject = active?.id === project.id;
    const expand = sameProject && groupAOnly && (target === "all" || typeof target === "object");
    if (!sameProject && dirty && !window.confirm("Miks ma niezapisane zmiany. Przejść do wybranego utworu?")) return;
    const sameVersion = project.refinement?.versions?.selected === active?.refinement?.versions?.selected;
    if (sameProject && sameVersion && !expand && project.refinement?.status === active?.refinement?.status) {
      if (target === "lyrics") { setTextTool("karaoke"); setTab("Tekst"); }
      if (target === "mix" || !target) setTab("Miks");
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
        path => request(path + versionQuery(project.refinement?.versions?.selected), { signal: controller.signal, headers: { "X-Song2Me-Layout": String(layout.length) } }), {
          signal: controller.signal,
          unchanged: expand || (sameProject && sameVersion && project.refinement?.status === "ready") ? engine.current?.buffers : undefined,
          progress: (done, stem) => setLoadingProject({ name: project.name, done, total: projectStems.length, current: trackLabel(stem) }),
        });
      controller.signal.throwIfAborted();
      if (sameProject && !sameVersion && active?.refinement?.status === "ready" && engine.current) {
        engine.current.pause();
        engine.current.buffers = buffers;
        setPlaying(false);
        setActive({ ...active, refinement: project.refinement });
        return;
      }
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
      setTab(target === "lyrics" ? "Tekst" : "Miks");
      setTextTool(target === "lyrics" ? "karaoke" : null);
      setNotationTool(null);
      setRecordOpen(false);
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
      openNotation();
    } finally {
      if (pendingPractice.current === resume) pendingPractice.current = null;
    }
  }

  async function startPractice(settings: PracticeSettings, instrument?: RiffInstrument) {
    const player = engine.current;
    if (!player || !mix || mix.end - mix.start < 0.05) return;
    const riff = instrument && player.riffExercise(mix, instrument);
    if (instrument && !riff) return;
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
      player.startPractice(settings, correction, current, riff);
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

  useEffect(() => {
    const pause = () => {
      engine.current?.pause();
      setPlaying(false);
      document.querySelectorAll("audio").forEach(audio => audio.pause());
    };
    window.addEventListener("song2me-lock", pause);
    return () => {
      window.removeEventListener("song2me-lock", pause);
      engine.current?.dispose();
      void context.current?.close();
    };
  }, []);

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
  // Switching the preview invalidates late lookup results. Keep it locked during a save.
  const canPreviewOriginal = !busy || Object.values(metadataLookup).includes(busy);
  useLayoutEffect(() => {
    if (view === "projects" && preview) {
      const source = shell.current?.querySelector<HTMLElement>(".preview-original");
      source?.focus({ preventScroll: true });
      source?.scrollIntoView({ block: "start" });
    }
  }, [view, preview?.id]);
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
    <span className="upload-icon"><Upload aria-hidden="true" size={22} /></span><strong>Dodaj utwór</strong>
    <small>Wybierz plik lub przeciągnij go tutaj</small>
    <small>MP3, WAV, FLAC, M4A · do 10 min i 100 MiB</small>
    <input type="file" accept=".mp3,.wav,.flac,.m4a" disabled={!!busy}
      onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ""; if (file) void action("Wysyłanie utworu…", () => upload(file)); }} />
  </label>;
  const list = <ul className="projects">{projectList.map((project) => <li key={project.id} className={active?.id === project.id ? "selected" : ""}>
    <span className="project-icon"><Music aria-hidden="true" size={18} /></span><div className="project-copy">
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
    {project.status === "ready" && (active?.id === project.id
      ? <button className="project-open" onClick={() => setView("studio")}>Wróć do Studia</button>
      : <IconButton className="project-open" label="Otwórz" hint={`Otwórz w Studiu: ${project.name}`} icon={AudioLines}
          disabled={!!busy} onClick={() => void action("Wczytywanie ścieżek…", () => open(project))}>Otwórz</IconButton>)}
    {["uploaded", "ready", "failed"].includes(project.status) && <IconButton className="project-open" icon={Headphones}
      label="Oryginał" hint="Odsłuch, separacja i informacje o utworze" disabled={!!busy} onClick={() => {
        if (view === "projects" && previewId === project.id) shell.current?.querySelector<HTMLElement>(".preview-original")?.focus();
        setPreviewId(project.id); setView("projects");
      }}>Oryginał</IconButton>}
    {project.status !== "running" && <IconButton className="quiet danger" label={`Usuń ${project.name}`} icon={Trash2}
      disabled={!!busy} onClick={() => void action("Usuwanie…", () => remove(project))} />}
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

  const showTransport = !!(active && mix && engine.current && view !== "projects");
  return <div className={showTransport ? "workspace with-player" : "workspace"}>
    {showTransport && active && mix && <Transport title={active.name} mix={mix} time={time} duration={duration}
      playing={playing} loop={loop} disabled={!playing && busy === tempoBusy} toggle={toggle} seek={seek}
      mark={markBoundary} repeat={() => updateLoop(!loop, mix)} volume={master => updateLevels({ ...mix, master })}
      beginDrag={history.beginDrag} endDrag={history.endDrag} />}
    <div className="app-shell" ref={shell}>
    {pendingExport && <div className="export-progress">
      <span>{busy}</span>
      <button onClick={() => pendingExport.abort()}>Anuluj eksport</button>
    </div>}
    {showLoad && loadingProject && <dialog className="loading-backdrop" ref={loadingDialog}
      aria-label="Wczytywanie projektu" onCancel={event => {
        event.preventDefault();
        pendingLoad.current?.controller.abort();
      }}>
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
    </dialog>}
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark">∿</span><span>song<span className="brand-accent">2</span>me<small>TWOJE STUDIO ĆWICZEŃ</small></span></div>
      <div className="sidebar-label">PRZESTRZEŃ ROBOCZA</div>
      <nav aria-label="Nawigacja główna" className="navigation">
        <button aria-current={view === "studio" ? "page" : undefined} onClick={() => setView("studio")}><SlidersHorizontal aria-hidden="true" /> Studio</button>
        <button aria-current={view === "projects" ? "page" : undefined} onClick={() => { engine.current?.pause(); setPlaying(false); setView("projects"); }}><FolderOpen aria-hidden="true" /> Projekty <small aria-hidden="true">{projects.length}</small></button>
        <button aria-current={view === "setlist" ? "page" : undefined} onClick={() => setView("setlist")}><ListMusic aria-hidden="true" /> Setlista</button>
        <button aria-current={view === "practice" ? "page" : undefined} onClick={() => setView("practice")}><Guitar aria-hidden="true" /> Ćwiczenia</button>
        <button onClick={() => location.assign("/offline.html")}><WifiOff aria-hidden="true" /> Offline</button>
      </nav>
      <SessionMenu/>
      <div className="side-bottom"><span className="online-dot" /> Prywatne studio <small>Twoja muzyka, Twoje tempo.</small></div>
    </aside>
    <main className="main-content">
      {!(view === "studio" && active) && <header className="topbar">
        <div><span className="breadcrumbs">SONG2ME <span>/</span> {views[view].crumb}</span><h1>{views[view].title}</h1></div>
        {view !== "projects" && <IconButton className="top-add" icon={Plus} label="Dodaj utwór" disabled={!!busy}
          onClick={() => { engine.current?.pause(); setPlaying(false); setPreviewId(null); setView("projects"); }}><span>Dodaj utwór</span></IconButton>}
      </header>}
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
        {!active || !mix || !engine.current ? <div className="empty-studio">
          <div className="empty-art" aria-hidden="true"><span>♪</span><i /><i /><i /><i /><i /><i /><i /><i /><i /></div>
          <h2>Wszystko zaczyna się od utworu</h2><p>Wybierz gotowy projekt lub dodaj własny plik. Przygotujemy ścieżki do Twojej następnej próby.</p>
          <button className="primary" onClick={() => setView("projects")}>Przejdź do projektów <span>→</span></button>
          {projects.some((project) => project.status === "ready") && <div className="quick-projects"><div className="section-label">GOTOWE DO ODTWORZENIA</div>{list}</div>}
        </div> : <>
          <header className="project-header">
            <div>
              <h1 title={active.name}>{active.name.replace(/\.[^.]+$/, "")}</h1>
              <div className="save-state"><span className={dirty ? "unsaved-dot" : "online-dot"} />
                {dirty ? "Niezapisane zmiany" : active.mix ? "Ustawienia zapisane" : "Ustawienia domyślne"}
              </div>
            </div>
            <div className="project-actions">
              <IconButton icon={Save} label="Zapisz miks" disabled={!!busy}
                onClick={() => void action("Zapisywanie…", saveMix)}>Zapisz miks</IconButton>
              <IconButton icon={Mic} label="Nagraj partię" disabled={!!busy || groupAOnly || !!engine.current.practiceProgress} onClick={event => {
                returnTo.current = event.currentTarget;
                engine.current?.pause();
                setPlaying(false);
                setRecordOpen(true);
              }}><span>Nagraj partię</span></IconButton>
              <IconButton icon={Presentation} label="Tryb sceniczny" disabled={!!busy || !!engine.current.practiceProgress}
                onClick={event => { returnTo.current = event.currentTarget; enterStage(); }}><span>Tryb sceniczny</span></IconButton>
              <IconButton icon={X} label="Zamknij projekt" disabled={!!busy} onClick={() => {
                if (dirty && !window.confirm("Miks ma niezapisane zmiany. Zamknąć projekt bez zapisu miksu?")) return;
                closeProject();
                setMessage("");
              }} />
            </div>
          </header>
          <StudioTabs tab={tab} select={chooseTab} />
          {busy === blockBusy && <div className="comparison-load">
            <span>{busy}</span>
            <button type="button" onClick={() => pendingPractice.current?.abort()}>Anuluj przygotowanie ćwiczenia</button>
          </div>}
          <div id="studio-tools" role="tabpanel" aria-labelledby={tabId(tab)} tabIndex={0}>
          <div hidden={tab !== "Miks"}>
          <div className="mixer-card" onPointerDownCapture={(event) => {
            if (event.target instanceof HTMLInputElement && event.target.type === "range") {
              event.target.setPointerCapture(event.pointerId);
              history.beginDrag();
            }
          }} onLostPointerCapture={history.endDrag} onPointerCancel={history.endDrag} onPointerUpCapture={history.endDrag}>
            <div className="mixer-top">
              <div className="mix-monitor">
                <IconButton label="Cofnij zmianę miksu" icon={Undo2} disabled={!history.canUndo || !!busy} onClick={() => stepMix(-1)} />
                <IconButton label="Ponów zmianę miksu" icon={Redo2} disabled={!history.canRedo || !!busy} onClick={() => stepMix(1)} />
                <StereoMeter player={engine.current} playing={playing} />
                <span>0 dBFS</span>
              </div>
              <div className="mixer-meta">
                <span>ŚCIEŻKI: {projectStems.length}</span>{active.model === "demucs_6s" && <span>HTDemucs 6s</span>}<span>WAV · 44.1 kHz</span>
                <IconButton icon={Headphones} label="Oryginał" hint="Odsłuchaj oryginalny utwór" disabled={!canPreviewOriginal} onClick={() => {
                  engine.current?.pause(); setPlaying(false); setPreviewId(active.id); setView("projects");
                }}>Oryginał</IconButton>
              </div>
            </div>
            {groupAOnly ? <div className="comparison-load">
              <span>Grupa A · 4 z 16 ścieżek. Do nagrywania i ćwiczeń z gitarą wczytaj pozostałe grupy
                (około {Math.ceil(duration * 44100 * 8 * 12 / 1024 ** 2)} MiB).</span>
              <button disabled={!!busy || !!engine.current.practiceProgress}
                onClick={() => void action("Wczytywanie grup B i C…", () => open(active, "all"))}>Wczytaj grupy B i C</button>
            </div> : active.stem_count === 16 && <div role="group" className="stem-groups" aria-label="Grupy porównania">
              {(["a", "b", "c"] as Group[]).map((g) => <div key={g}>{groupNames[g]}</div>)}
              <p>Łącz ścieżki z różnych grup przyciskami M i S.</p>
            </div>}
            <div className="timeline-header"><span>ŚCIEŻKI / GŁOŚNOŚĆ</span><div className="timeline-ruler"><span>0:00</span><span>{formatTime(duration / 4)}</span><span>{formatTime(duration / 2)}</span><span>{formatTime(duration * 3 / 4)}</span><span>{formatTime(duration)}</span></div></div>
            <div className="tracks">{projectStems.map((stem, index) => <div className={`track ${mix.tracks[stem]!.mute ? "is-muted" : ""}`} key={stem}>
              <div className="track-controls"><div className="track-name"><span className="track-number">{String(index + 1).padStart(2, "0")}</span><span className="track-color" style={{ background: colors[baseStem(stem)] }} /><label htmlFor={`gain-${stem}`}>{trackLabel(stem)}</label></div>
                <div className="track-buttons">
                  <IconButton aria-pressed={mix.tracks[stem]!.mute} label={`Wycisz: ${trackLabel(stem)}`}
                    hint={`${mix.tracks[stem]!.mute ? "Włącz" : "Wycisz"}: ${trackLabel(stem)}`}
                    onClick={() => trackChange(stem, { mute: !mix.tracks[stem]!.mute })}>M</IconButton>
                  <IconButton aria-pressed={mix.tracks[stem]!.solo} label={`Solo: ${trackLabel(stem)}`}
                    hint={`${mix.tracks[stem]!.solo ? "Wyłącz solo" : "Odsłuchaj osobno"}: ${trackLabel(stem)}`}
                    onClick={() => trackChange(stem, { solo: !mix.tracks[stem]!.solo })}>S</IconButton>
                </div>
                <div className="gain"><input id={`gain-${stem}`} type="range" min="0" max="1" step="0.01" value={mix.tracks[stem]!.gain} aria-valuetext={`${Math.round(mix.tracks[stem]!.gain * 100)} procent`} onChange={(event) => trackChange(stem, { gain: Number(event.target.value) })} /><output>{Math.round(mix.tracks[stem]!.gain * 100)}%</output></div>
                <div className="pan-control">
                  <span>L</span>
                  <input aria-label={`Panorama: ${trackLabel(stem)}`} type="range" min="-1" max="1" step="0.01"
                    value={mix.tracks[stem]!.pan ?? 0} aria-valuetext={panLabel(mix.tracks[stem]!.pan)}
                    onChange={(event) => trackChange(stem, { pan: Number(event.target.value) })} />
                  <span>P</span>
                  <IconButton label={`Wyśrodkuj panoramę: ${trackLabel(stem)} · ${panLabel(mix.tracks[stem]!.pan)}`}
                    disabled={!mix.tracks[stem]!.pan} onClick={() => trackChange(stem, { pan: 0 })}>
                    {panLabel(mix.tracks[stem]!.pan)}
                  </IconButton>
                </div></div>
              <div className="wave-area" onClick={(event) => { const rect = event.currentTarget.getBoundingClientRect(); seek(Math.max(0, Math.min(duration, (event.clientX - rect.left) / rect.width * duration))); }}>
                {rhythm.grid && <BeatGrid rhythm={rhythm} duration={duration} />}
                <div className="loop-region" style={{ left: percent(mix.start), width: percent(mix.end - mix.start), opacity: loop ? 1 : 0.35 }} />
                <Waveform buffer={engine.current!.buffers[stem]!} color={colors[baseStem(stem)]} /><div className="playhead" style={{ left: percent(time) }} />
              </div></div>)}</div>
            <MixEffectsPanel key={`effects-${active.id}`} mix={mix} stems={projectStems} label={trackLabel} busy={!!busy}
              onEq={(id, eq) => trackChange(id, { eq })}
              onLimit={enabled => void action("Ustawianie limitera…", () => changeLimiter(enabled))} />
          </div>
          </div>
          <div hidden={tab !== "Próba"}>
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
            </div>
            <RhythmPanel key={`rhythm-${active.id}`} player={engine.current} time={time} rhythm={rhythm} onChange={changeRhythm} />
            <PracticePanel key={`practice-${active.id}`} disabled={!!busy || mix.end - mix.start < 0.05}
              progress={engine.current.practiceProgress} stop={stopPractice}
              start={(settings) => void action(tempoBusy, () => startPractice(settings))} />
          </div>
          <div hidden={tab !== "Eksport"} className="export-tools">
            <div className="actions">
              <IconButton label="Pobierz cały miks" icon={Download} className="primary" disabled={!!busy}
                onClick={() => runExport("Eksport WAV…", signal => download(signal, false))}>Pobierz cały miks</IconButton>
              <IconButton label="Pobierz A–B" icon={Download} disabled={!!busy || mix.end - mix.start < 0.05}
                onClick={() => runExport("Eksport fragmentu…", signal => download(signal, true))}>Pobierz A–B</IconButton>
            </div>
            <div className="practice-tempo">
              <label><input type="checkbox" checked={practiceExport} disabled={!!busy}
                onChange={(event) => setPracticeExport(event.target.checked)} /> Eksportuj z tempem i tonacją odsłuchu</label>
              {practiceExport && <small>Zmiana tempa lub tonacji przy eksporcie WAV wymaga dodatkowej pamięci. Przy długim utworze możesz pobrać fragment A–B.</small>}
              <label><input type="checkbox" checked={matchWavLevel} disabled={!!busy}
                onChange={(event) => setMatchWavLevel(event.target.checked)} /> Wyrównaj głośność pobieranego miksu WAV</label>
              {matchWavLevel && <small>Cel −18 dBFS RMS, szczyty do −1 dBFS. Dotyczy całego miksu i fragmentu A–B.</small>}
              <small>{practiceExport ? "WAV: stałe tempo z chwili rozpoczęcia eksportu, bez metronomu i przewodnika nutowego." :
                "Eksport WAV zachowuje oryginalne tempo i tonację"}</small>
            </div>
            <details className="stem-downloads">
              <summary>Pobierz osobne ścieżki · {downloadStems.length} WAV</summary>
              <p>Pełne ścieżki stereo 44,1 kHz po separacji. Zachowują oryginalne tempo, tonację i poziomy sprzed miksowania.</p>
              <div>
                <a className="stem-archive" href={`/api/projects/${active.id}/stems.zip?layout=${downloadStems.length}${versionQuery(active.refinement?.versions?.selected, "&")}`}
                  download={`${active.name.replace(/\.[^.]+$/, "")}-sciezki.zip`}><Download aria-hidden="true" size={18} /> Wszystkie w ZIP</a>
                {downloadStems.map((stem) => <a key={stem} href={`/api/projects/${active.id}/stems/${stem}?layout=${downloadStems.length}${versionQuery(active.refinement?.versions?.selected, "&")}`}
                  download={`${active.name.replace(/\.[^.]+$/, "")}-${stem}.wav`} aria-label={`Pobierz WAV · ${trackLabel(stem)}`}>
                  <span style={{ background: colors[baseStem(stem)] }} />{trackLabel(stem)}
                </a>)}
              </div>
            </details>
            <div className="offline-save">
              <IconButton icon={WifiOff} label="Zapisz do ćwiczeń offline" disabled={!!busy} onClick={() => runExport("Zapisywanie na urządzeniu…", signal => download(signal, false, true))}>Zapisz do ćwiczeń offline</IconButton>
              <small>Zapisuje cały miks, tempo, tonację, tekst i A–B w tej przeglądarce. Zastępuje poprzednią kopię utworu. Dostęp bez logowania na tym urządzeniu.</small>
            </div>
          </div>
          <div hidden={tab !== "Miks"}>
          {active.stem_count === 4 && (() => {
            const latest = projects.find((project) => project.id === active.id) ?? active;
            const state = latest.refinement?.status ?? "none";
            const versions = latest.refinement?.versions;
            return <div id="refinement" tabIndex={-1}>
              {versions && active.refinement?.status === "ready" && <InstrumentVersions key={active.id}
                project={active.id} info={versions} loaded={active.refinement.versions?.selected ?? "sssss"}
                visible={tab === "Miks" && view === "studio"} playing={playing} pause={toggle}
                position={time} duration={duration} request={request} disabled={!!busy}
                load={() => void action("Wczytywanie ścieżek…", () => open(latest))}
                submit={(code, apply = false) => void action("Aktualizuję wersje…", async () => {
                  await request(`/api/projects/${active.id}/versions`, {
                    method: code ? "POST" : "DELETE", headers: { ...mutation, "Content-Type": "application/json" },
                    body: code ? JSON.stringify({ code, apply, previous: versions.selected }) : undefined,
                  });
                  await refresh();
                })}/>}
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
          </div>
          {tab === "Tekst" && <div className="tool-selector">
            <IconButton icon={Mic} label="Karaoke" onClick={() => setTextTool(karaokeOpen ? null : "karaoke")} aria-expanded={karaokeOpen}>Karaoke</IconButton>
            <IconButton icon={BookOpen} label="Śpiewnik" onClick={() => setTextTool(bookOpen ? null : "book")} aria-expanded={bookOpen}>Śpiewnik</IconButton>
          </div>}
          {tab === "Nuty" && <div className="tool-selector">
            <IconButton icon={Guitar} label="Nuty i tabulatura" aria-expanded={riffOpen} onClick={() => {
              if (riffOpen) setRestoredExercise(null);
              setNotationTool(riffOpen ? null : "riff");
            }}>Nuty i tabulatura</IconButton>
            <IconButton icon={Music} label="Pianino" aria-expanded={notationTool === "piano"} onClick={() => setNotationTool("piano")}>Pianino</IconButton>
            <IconButton icon={Music} label="Tonacja i akordy" aria-expanded={harmonyOpen}
              onClick={() => setNotationTool(harmonyOpen ? null : "harmony")}>Tonacja i akordy</IconButton>
          </div>}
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
                   chooseTab("Próba");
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
               editorOpen={harmonyOpen && tab === "Nuty"} book={bookOpen ? {
                  visible: textVisible,
                  tempo: engine.current.tempo, rhythm, guitarTrack: riffBuffer(engine.current.buffers, "guitar"),
                  title: active.name.replace(/\.[^.]+$/, ""), words, playing, toggle, download: downloadBlob,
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
           <div hidden={tab !== "Tekst"}>
           {karaokeOpen && <KaraokePanel key={`karaoke-${active.id}`} projectId={active.id} words={words} edits={lyrics} onSaved={lyricsSaved} request={request}
              visible={textVisible}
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
           </div>
           <div hidden={tab !== "Miks"}>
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
           </div>
           <div hidden={tab !== "Próba"}>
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
           </div>
           <div hidden={tab !== "Nuty"}>
             {coach && context.current && view === "studio" && <RiffCoach {...coach} context={context.current}
               buffers={engine.current.buffers} mix={mix} tempo={engine.current.tempo} semitones={engine.current.semitones}
               close={() => setCoach(null)} />}
             {notationTool === "piano" && <PianoPanel key={active.id} project={active.id} version={active.refinement?.versions?.selected} title={active.metadata?.title ? [active.metadata.artist, active.metadata.title].filter(Boolean).join(" — ") : active.name.replace(/\.[^.]+$/, "")}
               buffers={engine.current.buffers} mix={mix} position={time} playing={playing} toggle={toggle} visible={tab === "Nuty"} seek={seek} request={request} download={downloadBlob}
               refine={active.stem_count === 4 ? () => {nextFocus.current = "refinement";chooseTab("Miks")} : undefined}/>}
             {riffOpen && (() => {
                const fragmentId = selectedFragment?.start === mix.start && selectedFragment.end === mix.end
                  ? selectedFragment.id : null;
                const restored = restoredExercise?.fragment === fragmentId ? restoredExercise : null;
                return <RiffPanel key={`riff-${active.id}-${fragmentId}-${mix.start}-${mix.end}-${restored?.version ?? 0}`}
                  projectId={active.id} fragmentId={fragmentId} showRefinement={active.stem_count === 4 ? () => {
                    nextFocus.current = "refinement";
                    chooseTab("Miks");
                  } : undefined}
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
                  visible={tab === "Nuty"} exercisePlaying={playing}
                  exerciseTempo={engine.current!.exerciseTempo} exerciseTracks={mix.tracks}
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
                   rehearsalInstrument={engine.current!.rehearsalInstrument}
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
           </div>
          </div>
          {setlistPosition >= 0 && <div className="setlist-controls">
            <span>Setlista: {setlistPosition + 1} / {setlistProjects.length}</span>
            {nextProject ? <>
              <span>Kolejny utwór: {nextProject.name}</span>
              <IconButton icon={SkipForward} label="Następny" disabled={!!busy}
                onClick={() => openFromSetlist(nextProject.id)}>Następny</IconButton>
            </> : <span>Ostatni utwór</span>}
          </div>}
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
      {view === "projects" && <section className="projects-view">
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
          {preview && <section className="preview-original" tabIndex={-1} aria-label="Oryginalny utwór">
            <div className="source-heading"><span className="section-label">ORYGINALNY UTWÓR</span>
              <IconButton label="Zamknij podgląd" icon={X} disabled={!!busy} onClick={() => {
                setPreviewId(null);
                shell.current?.querySelector<HTMLInputElement>(".search input")?.focus();
              }} /></div><h2>{preview.name}</h2>
              <audio key={preview.id} ref={originalPlayer} controls preload="metadata" src={`/api/projects/${preview.id}/original`}>Twoja przeglądarka nie obsługuje odtwarzania tego pliku.</audio>
              {/\.mp3$/i.test(preview.name) && <a href={`/api/projects/${preview.id}/original`} download={preview.name}>Pobierz MP3</a>}
            <p>Jeśli przeglądarka nie odtwarza tego formatu, spróbuj pliku MP3 lub WAV.</p>
            <details key={preview.id} className="metadata"><summary>Informacje o utworze</summary>
            <fieldset aria-label="Dane utworu">
              {preview.has_cover && <img src={`/api/projects/${preview.id}/cover`} alt="Okładka albumu z pliku" style={{ maxWidth: 160, maxHeight: 160 }} />}
              {/^https:\/\/(?:i\.scdn\.co|[a-z0-9-]+\.mzstatic\.com)\//i.test(metadata.cover_url) && <div>
                <img src={metadata.cover_url} alt="Okładka z serwisu muzycznego" referrerPolicy="no-referrer" style={{ maxWidth: 160, maxHeight: 160 }} />
                {metadata.spotify_id && <a href={`https://open.spotify.com/track/${encodeURIComponent(metadata.spotify_id)}`} target="_blank" rel="noreferrer">Otwórz w Spotify</a>}
              </div>}
              {([["title", "Tytuł"], ["artist", "Wykonawca"], ["album", "Album"], ["release_date", "Data wydania"], ["genres", "Gatunek"], ["label", "Wytwórnia"], ["isrc", "ISRC"]] as const).map(([field, label]) =>
                 <label key={field}>{label}<input value={metadata[field]} disabled={!!busy} maxLength={field === "release_date" || field === "isrc" ? 64 : 255} onChange={(event) => setMetadata({ ...metadata, [field]: event.target.value })} /></label>)}
               <form onSubmit={(event) => {
                 event.preventDefault();
                 if (!busy && youtubeLink.trim()) void metadataAction(metadataLookup.youtube, current => fillFromYouTube(preview, current));
               }}>
                 <label>Link z YouTube<input type="url" required maxLength={2048} value={youtubeLink}
                   placeholder="https://youtu.be/…" onChange={(event) => setYoutubeLink(event.target.value)} /></label>
                 <button type="submit" disabled={!!busy || !youtubeLink.trim()}>Uzupełnij z linku YouTube</button>
               </form>
               <small>Zapisuje znalezione informacje w pustych polach. Do wyszukiwania używa linku i tekstu.</small>
              <button disabled={!!busy} onClick={() => void metadataAction(metadataLookup.recognize, async current => {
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
              <button type="button" disabled={!!busy || !spotifyLink.trim()} onClick={() => void metadataAction(metadataLookup.spotify, async current => {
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
            </fieldset></details>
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
          <div className="upload-note library-notifications">
            <p>Serwer rozdziela jeden utwór naraz. Możesz włączyć powiadomienia o wyniku, gdy karta jest w tle.</p>
            <button type="button" onClick={() => void toggleNotifications()}>
              {notificationsEnabled ? "Wyłącz powiadomienia" : "Włącz powiadomienia"}
            </button>
            {notificationFeedback && <p role="status">{notificationFeedback}</p>}
          </div></div>
          <div className="library-card"><div className="library-heading"><div><h2>Biblioteka <span>{projects.length}</span></h2></div><label className="search"><Search size={17} aria-hidden="true" /><input aria-label="Szukaj projektów" placeholder="Szukaj utworu" value={search} onChange={(event) => setSearch(event.target.value)} /></label></div>
          {projectList.length ? list : <div className="library-empty">{projects.length ? "Nie znaleziono pasujących projektów." : "Nie masz jeszcze żadnych projektów. Dodaj pierwszy utwór."}</div>}</div></div></section>}
       {view === "practice" && <section className="practice-view">
         {active && <div className="practice-link">
           <div><strong>{active.name}</strong><p>Ustaw tempo, włącz metronom lub wybierz fragment utworu.</p></div>
           <IconButton label="Otwórz próbę" icon={Headphones} onClick={() => { chooseTab("Próba"); setView("studio"); }}>Otwórz próbę</IconButton>
         </div>}
         <DailyPractice projects={projects} request={request} start={block => {
           const project = projectsById.get(block.project);
           if (project && !busy) void action("Wczytywanie ćwiczenia…", () => open(project, block));
         }} />
         <BackingPanel download={downloadBlob} />
      </section>}
      <footer className="footer"><span>SONG2ME <span> / </span> TWOJA PRZESTRZEŃ DO ĆWICZEŃ</span><span>Stworzone z myślą o muzyce ♫</span></footer>
    </main>
    </div>
    {view !== "projects" && !concert && !pendingExport && !loadingProject && !!(busy || message || error) &&
      <div className="global-feedback">
        {error ? <p role="alert" className="error">{error}</p> : <p role="status" className="feedback">{busy || message}</p>}
        {!busy && <IconButton label="Zamknij komunikat" icon={X} onClick={() => { setError(""); setMessage(""); }} />}
      </div>}
  </div>;
}

function panLabel(pan = 0) {
  return pan === 0 ? "Środek" : `${pan < 0 ? "L" : "P"} ${Math.round(Math.abs(pan) * 100)}`;
}

const displayId = new URLSearchParams(location.search).get("karaoke-display");
createRoot(document.getElementById("root")!).render(<SessionGate>{displayId ? <KaraokeDisplay channelId={displayId} /> : <App/>}</SessionGate>);
