import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { exportWav, Player, stems } from "./audio";
import type { Buffers, Mix, Stem, Track } from "./audio";
import { Waveform } from "./Waveform";
import "./style.css";

type Project = { id: string; name: string; status: string; error: string | null; mix: Mix | null; stem_count?: number; progress?: number | null };
type Group = "a" | "b" | "c";
const groupNames: Record<Group, string> = { a: "A · 4 z oryginału", b: "B · 6 z oryginału", c: "C · 6 z pozostałych" };
const groupStems = (group: Group): Stem[] => group === "a" ? ["vocals", "bass", "drums", "other"] : ["vocals", "bass", "drums", "guitar", "piano", "other"];
const labels = { vocals: "Wokal", instrumental: "Podkład", bass: "Bas", drums: "Perkusja", guitar: "Gitara", piano: "Pianino", other: "Pozostałe" };
const colors = { vocals: "#eeaa7d", instrumental: "#86d9bd", bass: "#78d8ae", drums: "#e1c66c", guitar: "#75bce9", piano: "#f29bb3", other: "#b1a3f0" };
const status = { uploaded: "Do odsłuchu", queued: "W kolejce", running: "Separacja w toku", ready: "Gotowy", failed: "Błąd" };
const formatTime = (time: number) => {
  const seconds = Math.floor(time);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
};

async function request(path: string, init?: RequestInit) {
  const response = await fetch(path, init);
  if (!response.ok) {
    const fallback = `Błąd serwera (${response.status}).`;
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : fallback);
  }
  return response;
}

const mutation = { "X-Song2Me-Request": "1" };

function App() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [active, setActive] = useState<Project | null>(null);
  const [mix, setMix] = useState<Mix | null>(null);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [loop, setLoop] = useState(false);
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [view, setView] = useState<"studio" | "projects" | "practice">("studio");
  const [search, setSearch] = useState("");
  const [dirty, setDirty] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [previewId, setPreviewId] = useState<string | null>(null);
  const [stemCount, setStemCount] = useState<2 | 4 | 6 | 16>(4);
  const [karaokeModel, setKaraokeModel] = useState<"demucs" | "melband">("demucs");
  const [group, setGroup] = useState<Group>("a");
  const groupTracks = useRef<Record<string, Track>>({});
  const [loadingProject, setLoadingProject] = useState<{name: string; done: number; total: number; current: string} | null>(null);
  const engine = useRef<Player | null>(null);
  const context = useRef<AudioContext | null>(null);

  async function refresh() {
    setProjects(await (await request("/api/projects")).json());
  }

  useEffect(() => {
    const load = () => refresh().catch((problem: Error) => setError(problem.message));
    void load();
    const interval = window.setInterval(load, 3000);
    return () => window.clearInterval(interval);
  }, []);

  useEffect(() => {
    if (!playing) return;
    let frame = 0;
    function tick() {
      const player = engine.current;
      if (!player) return;
      const position = player.time;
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
  }, [playing]);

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
    const { id } = await response.json();
    setPreviewId(id);
    setView("projects");
    await refresh();
    setMessage("Utwór dodany. Odsłuchaj go i wybierz liczbę ścieżek.");
  }

  async function open(project: Project) {
    engine.current?.pause();
    engine.current = null;
    setActive(null);
    setPlaying(false);
    setLoop(false);
    setTime(0);
    const comparison = project.stem_count === 16;
    setGroup("a");
    const savedTracks = (project.mix?.tracks ?? {}) as Record<string, Track>;
    groupTracks.current = comparison ? Object.fromEntries((["a", "b", "c"] as Group[]).flatMap((g) =>
      groupStems(g).map((stem) => [`${g}_${stem}`, savedTracks[`${g}_${stem}`] ?? { gain: 1, mute: false, solo: false }])
    )) : {};
    const projectStems = comparison ? groupStems("a") : stems.filter((stem) => (project.stem_count ?? 4) === 2 ? stem === "vocals" || stem === "instrumental" : stem !== "instrumental" && ((project.stem_count ?? 4) === 6 || (stem !== "guitar" && stem !== "piano")));
    setLoadingProject({ name: project.name, done: 0, total: projectStems.length, current: labels[projectStems[0]] });
    try {
      const audio = context.current ??= new AudioContext({ sampleRate: 44100 });
      await audio.resume();
      const buffers = {} as Buffers;
      for (const [index, stem] of projectStems.entries()) {
        setLoadingProject({ name: project.name, done: index, total: projectStems.length, current: labels[stem] });
        const response = await request(`/api/projects/${project.id}/stems/${comparison ? `a_${stem}` : stem}`);
        buffers[stem] = await audio.decodeAudioData(await response.arrayBuffer());
        setLoadingProject({ name: project.name, done: index + 1, total: projectStems.length, current: labels[stem] });
      }
      const player = new Player(audio, buffers);
      const saved = project.mix;
      engine.current = player;
      setMix(comparison ? { tracks: Object.fromEntries(projectStems.map((stem) => [stem, groupTracks.current[`a_${stem}`]])), start: Math.min(saved?.start ?? 0, player.duration), end: Math.min(saved?.end ?? player.duration, player.duration) }
        : saved ? { ...saved, start: Math.min(saved.start, player.duration), end: Math.min(saved.end, player.duration) }
        : { tracks: Object.fromEntries(projectStems.map((stem) => [stem, { gain: 1, mute: false, solo: false }])) as Mix["tracks"],
            start: 0, end: player.duration });
      setActive(project);
      setView("studio");
      setDirty(false);
    } finally {
      setLoadingProject(null);
    }
  }

  function trackChange(stem: Stem, patch: Partial<Track>) {
    if (!mix) return;
    const updated = { ...mix, tracks: { ...mix.tracks, [stem]: { ...mix.tracks[stem]!, ...patch } } };
    if (active?.stem_count === 16) groupTracks.current[`${group}_${stem}`] = updated.tracks[stem]!;
    setMix(updated);
    setDirty(true);
    engine.current?.update(updated);
  }

  async function switchGroup(next: Group) {
    if (!active || !mix || !engine.current || next === group) return;
    const previous = engine.current;
    const position = previous.time;
    const wasPlaying = previous.playing;
    previous.pause();
    setPlaying(false);
    setTime(position);
    const selected = groupStems(next);
    setLoadingProject({ name: active.name, done: 0, total: selected.length, current: labels[selected[0]] });
    try {
      const audio = context.current!;
      const buffers = {} as Buffers;
      for (const [index, stem] of selected.entries()) {
        setLoadingProject({ name: active.name, done: index, total: selected.length, current: labels[stem] });
        const response = await request(`/api/projects/${active.id}/stems/${next}_${stem}`);
        buffers[stem] = await audio.decodeAudioData(await response.arrayBuffer());
      }
      const player = new Player(audio, buffers);
      const updated: Mix = { ...mix, tracks: Object.fromEntries(selected.map((stem) => [stem, groupTracks.current[`${next}_${stem}`]])) };
      engine.current = player;
      setGroup(next);
      setMix(updated);
      if (wasPlaying) { player.play(position, updated, loop); setPlaying(true); }
      else player.pause(position);
    } finally {
      setLoadingProject(null);
    }
  }

  function seek(position: number) {
    if (!engine.current || !mix) return;
    if (playing) engine.current.play(position, mix, loop);
    else engine.current.pause(position);
    setTime(engine.current.time);
  }

  function updateLoop(enabled: boolean, updated: Mix) {
    const shouldLoop = enabled && updated.end - updated.start >= 0.05;
    setLoop(shouldLoop);
    setMix(updated);
    setDirty(true);
    if (playing && engine.current) engine.current.play(engine.current.time, updated, shouldLoop);
  }

  function toggle() {
    const player = engine.current;
    if (!player || !mix) return;
    if (playing) player.pause();
    else player.play(time, mix, loop);
    setTime(player.time);
    setPlaying(player.playing);
  }

  async function download(fragment: boolean) {
    if (!engine.current || !mix || !active) return;
    const blob = await exportWav(engine.current.buffers, mix, fragment);
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.download = `${active.name.replace(/\.[^.]+$/, "")}-${fragment ? "fragment" : "podklad"}.wav`;
    anchor.href = url;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function remove(project: Project) {
    if (!window.confirm(`Usunąć projekt „${project.name}”?`)) return;
    await request(`/api/projects/${project.id}`, { method: "DELETE", headers: mutation });
    if (previewId === project.id) setPreviewId(null);
    if (active?.id === project.id) {
      engine.current?.pause();
      engine.current = null;
      setPlaying(false);
      setActive(null);
    }
    await refresh();
  }

  const duration = engine.current?.duration ?? 0;
  const percent = (value: number) => duration ? `${Math.max(0, Math.min(100, value / duration * 100))}%` : "0%";
  const projectList = projects.filter((project) => project.name.toLocaleLowerCase().includes(search.toLocaleLowerCase()));
  const preview = projects.find((project) => project.id === previewId);
  const projectStems = stems.filter((stem) => engine.current?.buffers[stem]);
  const uploadControl = <label className={`upload ${dragging ? "dragging" : ""}`}
    onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
    onDragLeave={() => setDragging(false)}
    onDrop={(event) => { event.preventDefault(); setDragging(false); const file = event.dataTransfer.files[0]; if (file && !busy) void action("Wysyłanie utworu…", () => upload(file)); }}>
    <span className="upload-icon">↑</span><strong>Dodaj utwór</strong>
    <small>Wybierz plik lub przeciągnij go tutaj</small>
    <small>MP3, WAV, FLAC, M4A · do 5 min i 100 MiB</small>
    <input type="file" accept=".mp3,.wav,.flac,.m4a" disabled={!!busy}
      onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ""; if (file) void action("Wysyłanie utworu…", () => upload(file)); }} />
  </label>;
  const list = <ul className="projects">{projectList.map((project) => <li key={project.id} className={active?.id === project.id ? "selected" : ""}>
    <span className="project-icon">♫</span><div className="project-copy">
      <strong title={project.name}>{project.name}</strong>
      <small className={project.status === "failed" ? "error" : ""}><span className={`status-dot ${project.status}`} />{project.error || (project.status === "running" && project.progress ? `Separacja — przebieg ${project.progress}/3` : status[project.status as keyof typeof status] || project.status)}</small>
    </div>
    {project.status === "ready" && <button className="project-open" disabled={!!busy || active?.id === project.id} onClick={() => void action("Wczytywanie ścieżek…", () => open(project))}>{active?.id === project.id ? "Otwarto" : "Otwórz"}</button>}
    {["uploaded", "ready", "failed"].includes(project.status) && <button className="project-open" disabled={!!busy} onClick={() => { setPreviewId(project.id); setView("projects"); }}>Oryginał</button>}
    {project.status !== "running" && <button className="quiet" aria-label={`Usuń ${project.name}`} disabled={!!busy} onClick={() => void action("Usuwanie…", () => remove(project))}>×</button>}
  </li>)}</ul>;

  return <div className="app-shell">
    {loadingProject && <div className="loading-backdrop">
      <section className="loading-card" role="status" aria-live="polite">
        <span className="loading-spinner" aria-hidden="true" />
        <h2>Wczytywanie projektu</h2>
        <p className="loading-name">{loadingProject.name}</p>
        <p>Pobieranie i przygotowywanie ścieżek do odtwarzania.</p>
        <progress aria-label="Wczytywanie ścieżek" max={loadingProject.total} value={loadingProject.done} />
        <div className="loading-detail"><span>{loadingProject.current}</span><strong>{loadingProject.done} z {loadingProject.total} ścieżek · {Math.round(loadingProject.done / loadingProject.total * 100)}%</strong></div>
        <small>Większe pliki mogą wczytywać się dłużej. Nie zamykaj karty.</small>
      </section>
    </div>}
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark">∿</span><span>song<span className="brand-accent">2</span>me<small>TWOJE STUDIO ĆWICZEŃ</small></span></div>
      <div className="sidebar-label">PRZESTRZEŃ ROBOCZA</div>
      <nav aria-label="Nawigacja główna" className="navigation">
        <button aria-current={view === "studio" ? "page" : undefined} onClick={() => setView("studio")}><span aria-hidden="true">▦</span> Studio</button>
        <button aria-current={view === "projects" ? "page" : undefined} onClick={() => { engine.current?.pause(); setPlaying(false); setView("projects"); }}><span aria-hidden="true">▤</span> Projekty <small aria-hidden="true">{projects.length}</small></button>
        <button aria-current={view === "practice" ? "page" : undefined} onClick={() => setView("practice")}><span aria-hidden="true">◈</span> Ćwiczenia</button>
      </nav>
      <div className="side-bottom"><span className="online-dot" /> Prywatne studio <small>Twoja muzyka, Twoje tempo.</small></div>
    </aside>
    <main className="main-content">
      <header className="topbar"><div><span className="breadcrumbs">SONG2ME <span>/</span> {view === "studio" ? "STUDIO" : view === "projects" ? "PROJEKTY" : "ĆWICZENIA"}</span><h1>{view === "studio" ? "Twoje studio" : view === "projects" ? "Twoje projekty" : "Przestrzeń do ćwiczeń"}</h1></div>
        <button className="top-add" onClick={() => { engine.current?.pause(); setPlaying(false); setView("projects"); }}>＋ <span>Dodaj utwór</span></button></header>
      {view === "studio" && <section className="studio-view">
        <div className="studio-heading"><div><div className="section-kicker"><span className="online-dot" /> MIKSER ŚCIEŻEK</div><h2>{active ? active.name.replace(/\.[^.]+$/, "") : "Miejsce na Twoją muzykę"}</h2><p>{active ? "Dostosuj ścieżki i ćwicz we własnym rytmie." : "Dodaj utwór, rozdziel ścieżki i przygotuj własny podkład."}</p></div>
          {active && <div className="save-state"><span className={dirty ? "unsaved-dot" : "online-dot"} />{dirty ? "Niezapisane zmiany" : active.mix ? "Ustawienia zapisane" : "Ustawienia domyślne"}</div>}</div>
        {!active || !mix || !engine.current ? <div className="empty-studio">
          <div className="empty-art" aria-hidden="true"><span>♪</span><i /><i /><i /><i /><i /><i /><i /><i /><i /></div>
          <h3>Wszystko zaczyna się od utworu</h3><p>Wybierz gotowy projekt lub dodaj własny plik. Przygotujemy ścieżki do Twojej następnej próby.</p>
          <button className="primary" onClick={() => setView("projects")}>Przejdź do projektów <span>→</span></button>
          {projects.some((project) => project.status === "ready") && <div className="quick-projects"><div className="section-label">GOTOWE DO ODTWORZENIA</div>{list}</div>}
        </div> : <>
          <div className="mixer-card">
            <div className="mixer-top"><div><span className="section-label">AKTYWNY PROJEKT</span><strong>{active.name}</strong></div><div className="mixer-meta"><span>{projectStems.length} ŚCIEŻKI</span><span>WAV · 44.1 kHz</span><button onClick={() => { engine.current?.pause(); setPlaying(false); setPreviewId(active.id); setView("projects"); }}>Oryginał</button></div></div>
            {active.stem_count === 16 && <div aria-label="Grupy porównania">
              {(["a", "b", "c"] as Group[]).map((g) => <div key={g}>
                <button aria-pressed={group === g} disabled={!!busy} onClick={() => void action("Wczytywanie grupy…", () => switchGroup(g))}>{groupNames[g]}</button>
                <small> {groupStems(g).map((stem) => labels[stem]).join(" · ")}</small>
              </div>)}
              <p>Odtwarzana i eksportowana jest tylko aktywna grupa.</p>
            </div>}
            <div className="timeline-header"><span>ŚCIEŻKI / GŁOŚNOŚĆ</span><div className="timeline-ruler"><span>0:00</span><span>{formatTime(duration / 4)}</span><span>{formatTime(duration / 2)}</span><span>{formatTime(duration * 3 / 4)}</span><span>{formatTime(duration)}</span></div></div>
            <div className="tracks">{projectStems.map((stem, index) => <div className={`track ${mix.tracks[stem]!.mute ? "is-muted" : ""}`} key={stem}>
              <div className="track-controls"><div className="track-name"><span className="track-number">{String(index + 1).padStart(2, "0")}</span><span className="track-color" style={{ background: colors[stem] }} /><label htmlFor={`gain-${stem}`}>{labels[stem]}</label></div>
                <div className="track-buttons"><button aria-pressed={mix.tracks[stem]!.mute} aria-label={`Wycisz: ${labels[stem]}`} onClick={() => trackChange(stem, { mute: !mix.tracks[stem]!.mute })}>M</button><button aria-pressed={mix.tracks[stem]!.solo} aria-label={`Solo: ${labels[stem]}`} onClick={() => trackChange(stem, { solo: !mix.tracks[stem]!.solo })}>S</button></div>
                <div className="gain"><input id={`gain-${stem}`} type="range" min="0" max="1" step="0.01" value={mix.tracks[stem]!.gain} aria-valuetext={`${Math.round(mix.tracks[stem]!.gain * 100)} procent`} onChange={(event) => trackChange(stem, { gain: Number(event.target.value) })} /><output>{Math.round(mix.tracks[stem]!.gain * 100)}%</output></div></div>
              <div className="wave-area" onClick={(event) => { const rect = event.currentTarget.getBoundingClientRect(); seek(Math.max(0, Math.min(duration, (event.clientX - rect.left) / rect.width * duration))); }}>
                <div className="loop-region" style={{ left: percent(mix.start), width: percent(mix.end - mix.start), opacity: loop ? 1 : 0.35 }} />
                <Waveform buffer={engine.current!.buffers[stem]!} color={colors[stem]} /><div className="playhead" style={{ left: percent(time) }} />
              </div></div>)}</div>
            <div className="transport"><button className="play-button" onClick={toggle} aria-label={playing ? "Pauza" : "Odtwórz"}>{playing ? "Ⅱ" : "▶"}</button><div className="time-display"><strong>{formatTime(time)}</strong><span> / {formatTime(duration)}</span></div>
              <input aria-label="Pozycja odtwarzania" aria-valuetext={`${formatTime(time)} z ${formatTime(duration)}`} type="range" min="0" max={duration} step="0.01" value={time} onChange={(event) => seek(Number(event.target.value))} />
              <div className="loop"><span className="loop-label">PĘTLA</span><button onClick={() => updateLoop(loop, { ...mix, start: Math.min(time, mix.end) })}>A <strong>{formatTime(mix.start)}</strong></button><button onClick={() => updateLoop(loop, { ...mix, end: Math.max(time, mix.start) })}>B <strong>{formatTime(mix.end)}</strong></button><button aria-pressed={loop} disabled={mix.end - mix.start < 0.05} onClick={() => updateLoop(!loop, mix)}>↻ <span>A–B</span></button></div></div>
          </div>
          <div className="under-mixer"><div className="tip"><span>✦</span><p><strong>Skup się na swojej partii</strong><br />Wycisz ścieżkę przyciskiem M lub odsłuchaj ją osobno przez S.</p></div>
            <div className="actions"><button disabled={!!busy} onClick={() => void action("Zapisywanie…", async () => { const savedMix = active.stem_count === 16 ? { ...mix, tracks: groupTracks.current } : mix; await request(`/api/projects/${active.id}/mix`, { method: "PUT", headers: { ...mutation, "Content-Type": "application/json" }, body: JSON.stringify(savedMix) }); await refresh(); setActive({ ...active, mix: savedMix as Mix }); setDirty(false); setMessage("Zapisano ustawienia miksu."); })}>Zapisz miks</button>
              <button disabled={!!busy || mix.end - mix.start < 0.05} onClick={() => void action("Eksport fragmentu…", () => download(true))}>Pobierz A–B</button>
              <button className="primary" disabled={!!busy} onClick={() => void action("Eksport WAV…", () => download(false))}>↓ Pobierz cały miks</button></div></div>
          <div className="future-strip"><div><span className="preview-badge">W planach</span><strong>Zapisane fragmenty</strong><span>Wracaj do ulubionych części utworu.</span></div><button onClick={() => setView("practice")}>Poznaj plany →</button></div>
        </>}
      </section>}
      {view === "projects" && <section className="projects-view"><div className="page-intro"><span className="section-kicker">TWOJA BIBLIOTEKA</span><h2>Każda próba zaczyna się tutaj.</h2><p>Dodaj utwór, a przygotujemy ścieżki do Twojego miksu.</p></div>
        <div className="library-grid"><div>{uploadControl}<div role="status" className="feedback">{busy || message}</div>{error && <p role="alert" className="error">{error}</p>}
          {preview && <section className="preview-original"><span className="section-label">ORYGINALNY UTWÓR</span><h3>{preview.name}</h3>
            <audio key={preview.id} controls preload="metadata" src={`/api/projects/${preview.id}/original`}>Twoja przeglądarka nie obsługuje odtwarzania tego pliku.</audio>
            <p>Jeśli przeglądarka nie odtwarza tego formatu, spróbuj pliku MP3 lub WAV.</p>
            {["uploaded", "failed"].includes(preview.status) && <><fieldset><legend>Wybierz liczbę ścieżek</legend>
              <label><input type="radio" name="stem-count" checked={stemCount === 2} onChange={() => setStemCount(2)} /> Karaoke — wokal i podkład</label>
              <label><input type="radio" name="stem-count" checked={stemCount === 4} onChange={() => setStemCount(4)} /> 4 ścieżki</label>
              <label><input type="radio" name="stem-count" checked={stemCount === 6} onChange={() => setStemCount(6)} /> 6 ścieżek</label>
              <label><input type="radio" name="stem-count" checked={stemCount === 16} onChange={() => setStemCount(16)} /> Test Demucs — porównaj 3 przebiegi</label></fieldset>
              {stemCount === 2 && <fieldset><legend>Model karaoke</legend>
                <label><input type="radio" name="karaoke-model" checked={karaokeModel === "demucs"} onChange={() => setKaraokeModel("demucs")} /> Demucs — szybsze</label>
                <label><input type="radio" name="karaoke-model" checked={karaokeModel === "melband"} onChange={() => setKaraokeModel("melband")} /> Mel-Band — wolniejsze</label></fieldset>}
              <p>{stemCount === 16 ? "Trzy przebiegi Demucs: 4 i 6 ścieżek z oryginału oraz 6 z pozostałych. Zadanie zajmuje kolejkę; limit to 45 minut." : stemCount === 2 ? karaokeModel === "demucs" ? "Demucs rozdzieli wokal i przygotuje podkład. Limit czasu to 15 minut." : "Mel-Band RoFormer oddziela wokal od podkładu. Na tym serwerze pełny utwór może przetwarzać się wiele godzin, zajmując kolejkę; limit to 4 godziny." : stemCount === 4 ? "Wokal, bas, perkusja i pozostałe instrumenty." : "Dodatkowo gitara i pianino. Model eksperymentalny — pianino może zawierać artefakty."}</p>
              <button className="primary" disabled={!!busy} onClick={() => void action("Dodawanie do kolejki…", async () => {
                await request(`/api/projects/${preview.id}/separate`, { method: "POST", headers: { ...mutation, "Content-Type": "application/json" }, body: JSON.stringify(stemCount === 2 ? { stem_count: stemCount, model: karaokeModel } : stemCount === 16 ? { stem_count: 16, model: "demucs" } : { stem_count: stemCount }) });
                await refresh(); setMessage("Utwór został dodany do kolejki separacji.");
              })}>Rozdziel ścieżki</button></>}
            {preview.status === "ready" && <button onClick={() => void action("Wczytywanie ścieżek…", () => open(preview))}>Otwórz mikser</button>}
          </section>}
          <div className="upload-note"><strong>Twoje pliki są prywatne</strong><p>Przetwarzanie odbywa się na Twoim serwerze. W danej chwili rozdzielany jest jeden utwór.</p></div></div>
          <div className="library-card"><div className="library-heading"><div><span className="section-label">BIBLIOTEKA</span><h3>Ostatnie projekty <span>{projects.length}</span></h3></div><label className="search"><span>⌕</span><input aria-label="Szukaj projektów" placeholder="Szukaj utworu" value={search} onChange={(event) => setSearch(event.target.value)} /></label></div>
          {projectList.length ? list : <div className="library-empty">{projects.length ? "Nie znaleziono pasujących projektów." : "Nie masz jeszcze żadnych projektów. Dodaj pierwszy utwór."}</div>}</div></div></section>}
      {view === "practice" && <section className="practice-view"><div className="page-intro"><span className="section-kicker">ĆWICZ PO SWOJEMU</span><h2>Więcej miejsca na Twój rozwój.</h2><p>Pomysły na narzędzia, które pomogą Ci wykorzystać każdą próbę. Wszystkie poniższe widoki są przykładowe.</p></div>
        <div className="preview-grid"><article className="preview-card feature-preview"><span className="preview-badge">W planach</span><div className="preview-visual tempo-visual"><span>75%</span><strong>90%</strong><span>100%</span></div><h3>Tempo bez zmiany tonacji</h3><p>Zwolnij trudny fragment, zachowując oryginalną wysokość dźwięku.</p></article>
          <article className="preview-card"><span className="preview-badge">W planach</span><div className="preview-visual marker-visual"><span>0:42 — 1:08 <strong>Refren</strong></span><span>1:34 — 1:48 <strong>Przejście</strong></span></div><h3>Zapisane pętle i markery</h3><p>Zachowuj fragmenty i wracaj do nich podczas kolejnej próby.</p></article>
          <article className="preview-card"><span className="preview-badge">W planach</span><div className="preview-visual modes-visual"><span>♪<small>Bas</small></span><span>♬<small>Wokal</small></span><span>◉<small>Perkusja</small></span></div><h3>Tryby ćwiczeń</h3><p>Ćwicz bas, zaśpiewaj z podkładem lub zagraj z perkusją.</p></article>
          <article className="preview-card"><span className="preview-badge">W planach</span><div className="preview-visual record-visual"><span>●</span><i>▂▃▅▆▃▂▅▇▅▃▂▅▆▃▂▅</i><small>PRZYKŁAD</small></div><h3>Nagraj własną partię</h3><p>Porównaj swoją grę lub śpiew z oryginalną ścieżką.</p></article>
          <article className="preview-card"><span className="preview-badge">W planach</span><div className="preview-visual lyrics-visual"><span>Am &nbsp;&nbsp;&nbsp; F &nbsp;&nbsp;&nbsp; C &nbsp;&nbsp;&nbsp; G</span><i>Tekst zsynchronizowany z muzyką</i><i>Akordy zawsze pod ręką</i></div><h3>Tekst i akordy</h3><p>Śledź tekst oraz akordy razem z odtwarzanym utworem.</p></article></div>
      </section>}
      {view !== "projects" && <div className="global-feedback"><p role="status" className="feedback">{busy || message}</p>{error && <p role="alert" className="error">{error}</p>}</div>}
      <footer className="footer"><span>SONG2ME <span> / </span> TWOJA PRZESTRZEŃ DO ĆWICZEŃ</span><span>Stworzone z myślą o muzyce ♫</span></footer>
    </main>
  </div>;
}

createRoot(document.getElementById("root")!).render(<App/>);
