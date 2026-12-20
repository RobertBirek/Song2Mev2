import { useEffect, useState } from "react";
import { dailyPlan, hasResults, readResults, resultKey, resultPrefix, type PracticeBlock, type PracticeEntry, type Result } from "./riffProgress";
import type { Fragment } from "./SavedFragments";
import "./dailyPractice.css";

type Props = {
  projects: { id: string; name: string; status: string }[];
  request: (path: string, init?: RequestInit) => Promise<Response>;
  start: (block: PracticeBlock) => void;
};

function metric(field: "pitch" | "rhythm", last: Result, previous?: Result) {
  const percent = Math.round(100 * last[field] / last.total);
  if (!previous) return `${percent}%`;
  const delta = Math.round(100 * (last[field] - previous[field]) / last.total);
  return `${percent}% (${delta ? `${delta > 0 ? "+" : "−"}${Math.abs(delta)} p.p.` : "bez zmian"})`;
}

function Trend({ results }: Pick<PracticeEntry, "results">) {
  const [last, previous] = results;
  const rows = results.slice().reverse();
  return <>
    <small>Tempo próby: {Math.round(last.tempo * 100)}%
      {last.semitones !== 0 && ` · Transpozycja: ${last.semitones > 0 ? "+" : ""}${last.semitones}`}</small>
    {previous ? <svg viewBox="0 0 300 78" role="img" aria-label="Wysokość i rytm od najstarszej porównywalnej próby">
      <path d="M4 5H296M4 39H296M4 73H296" stroke="var(--line)" />
      {(["pitch", "rhythm"] as const).map(field => {
        const points = rows.map((r, index) => ({
          x: 4 + index * 292 / (rows.length - 1), y: 73 - 68 * r[field] / r.total,
        }));
        return <g key={field} stroke={field === "pitch" ? "var(--teal)" : "var(--accent)"}>
          <polyline fill="none" strokeWidth="2" strokeDasharray={field === "rhythm" ? "5 4" : undefined}
            points={points.map(p => `${p.x},${p.y}`).join(" ")} />
          {points.map((p, index) => <circle key={index} cx={p.x} cy={p.y} r="2" fill="var(--panel)" />)}
        </g>;
      })}
    </svg> : <p>Brak porównywalnej próby. Trend pojawi się po dwóch próbach w tych samych warunkach.</p>}
    <div className="daily-scores">
      <span>Wysokość {metric("pitch", last, previous)}</span>
      <span>Rytm {metric("rhythm", last, previous)}</span>
    </div>
  </>;
}

export function DailyPractice({ projects, request, start }: Props) {
  const [blocks, setBlocks] = useState<PracticeBlock[] | null>(null);
  const [incomplete, setIncomplete] = useState(false);
  const [resultsVersion, setResultsVersion] = useState(0);
  useEffect(() => {
    function changed(event: StorageEvent) {
      if (event.key === null || event.key.startsWith(resultPrefix)) setResultsVersion(n => n + 1);
    }
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, []);
  // Polling replaces the project array even when no relevant song has changed.
  const ready = JSON.stringify(projects.filter(p => p.status === "ready")
    .map(({ id, name }) => ({ id, name })).sort((a, b) => a.id.localeCompare(b.id)));
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function load() {
      const entries: PracticeEntry[] = [];
      let failed = false;
      const songs: { id: string; name: string }[] = JSON.parse(ready);
      for (const project of songs) {
        if (signal.aborted) return;
        if (!hasResults(project.id)) continue;
        try {
          const response = await request(`/api/projects/${project.id}/fragments`, { signal });
          const fragments: Fragment[] = await response.json();
          for (const fragment of fragments) for (const instrument of ["bass", "guitar"] as const) {
            const results = readResults(resultKey(project.id, fragment.id, instrument, fragment.start, fragment.end));
            if (results.length) entries.push({ project: project.id, title: project.name, fragment, instrument, results });
          }
        } catch { failed = true; }
      }
      if (!signal.aborted) {
        setBlocks(dailyPlan(entries));
        setIncomplete(failed);
      }
    }
    void load();
    return () => controller.abort();
  }, [ready, request, resultsVersion]);
  return <section className="daily" aria-label="Plan na 15 minut">
    <h3>Plan na 15 minut</h3>
    {incomplete && <p>Nie udało się pobrać części fragmentów.</p>}
    {!blocks ? <p>Wczytywanie prób…</p> : !blocks.length ?
      <p>Wybierz zapisany fragment w studiu i nagraj próbę w panelu „Trener riffu”. Plan korzysta z wyników w tej przeglądarce.</p>
      : <>
        <p>Najpierw trudniejsze fragmenty. Porównujemy próby z tym samym tempem, tonacją i liczbą nut.
          Po dwóch kolejnych wynikach powyżej 90% proponujemy szybsze tempo. Pętla ruszy po czterech uderzeniach.</p>
        <div>{blocks.map(block => {
          const last = block.results[0];
          return <article key={`${block.project}:${block.fragment.id}:${block.instrument}`} data-seconds={block.seconds}>
            <small>{block.title} · {block.instrument === "bass" ? "Bas" : "Gitara"}</small>
            <h4>{block.fragment.name} · {Math.floor(block.seconds / 60)} min {block.seconds % 60 ? "30 s" : ""}</h4>
            <Trend results={block.results} />
            <strong>{last.pitch < last.rhythm ? "Popracuj nad wysokością dźwięków. Zagraj każdą nutę osobno."
              : last.rhythm < last.pitch ? "Popracuj nad rytmem. Wystukaj wejścia przed zagraniem partii."
              : last.pitch === last.total ? "Utrzymaj czyste dźwięki i równy rytm."
              : "Poćwicz wysokość i rytm. Najpierw wystukaj rytm, potem dodaj nuty."}</strong>
            <small>Opanowane tempo: {block.mastered ? `${Math.round(block.mastered * 100)}%` : "jeszcze nieustalone"}</small>
            <button className="primary" onClick={() => start(block)}>Ćwicz w pętli · {Math.round(block.tempo * 100)}%</button>
          </article>;
        })}</div>
      </>}
  </section>;
}
