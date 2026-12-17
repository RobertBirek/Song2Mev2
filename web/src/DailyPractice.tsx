import { useEffect, useState } from "react";
import { dailyPlan, hasResults, readResults, resultKey, type PracticeBlock, type PracticeEntry } from "./riffProgress";
import type { Fragment } from "./SavedFragments";
import "./dailyPractice.css";

type Props = {
  projects: { id: string; name: string; status: string }[];
  request: (path: string, init?: RequestInit) => Promise<Response>;
  start: (block: PracticeBlock) => void;
};

function Trend({ results }: PracticeEntry) {
  const rows = results.slice().reverse();
  return <svg viewBox="0 0 300 78" role="img" aria-label="Wysokość, rytm i tempo od najstarszej próby">
    <path d="M4 5H296M4 39H296M4 73H296" stroke="var(--line)" />
    {(["pitch", "rhythm", "tempo"] as const).map((field, i) => {
      const points = rows.map((r, index) => {
        const x = rows.length === 1 ? 150 : 4 + index * 292 / (rows.length - 1);
        const y = 73 - 68 * (field === "tempo" ? r.tempo : r[field] / r.total);
        return { x, y };
      });
      return <g key={field} stroke={["var(--teal)", "var(--accent)", "#eeaa7d"][i]}>
        <polyline fill="none" strokeWidth="2" strokeDasharray={i === 2 ? "5 4" : undefined}
          points={points.map(p => `${p.x},${p.y}`).join(" ")} />
        {points.map((p, index) => <circle key={index} cx={p.x} cy={p.y} r="2" fill="var(--panel)" />)}
      </g>;
    })}
  </svg>;
}

export function DailyPractice({ projects, request, start }: Props) {
  const [blocks, setBlocks] = useState<PracticeBlock[] | null>(null);
  const [incomplete, setIncomplete] = useState(false);
  // Polling replaces the project array even when no relevant song has changed.
  const ready = JSON.stringify(projects.filter(p => p.status === "ready" && hasResults(p.id))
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
  }, [ready, request]);
  return <section className="daily" aria-label="Plan na 15 minut">
    <h3>Plan na 15 minut</h3>
    {incomplete && <p>Nie udało się pobrać części fragmentów.</p>}
    {!blocks ? <p>Wczytywanie prób…</p> : !blocks.length ?
      <p>Wybierz zapisany fragment w studiu i nagraj próbę w panelu „Trener riffu”. Plan korzysta z wyników w tej przeglądarce.</p>
      : <>
        <p>Najpierw słabsze wyniki. Dwie kolejne próby powyżej 90% na tym samym poziomie potwierdzają opanowanie tempa.</p>
        <div>{blocks.map(block => {
          const last = block.results[0];
          return <article key={`${block.project}:${block.fragment.id}:${block.instrument}`} data-seconds={block.seconds}>
            <small>{block.title} · {block.instrument === "bass" ? "Bas" : "Gitara"}</small>
            <h4>{block.fragment.name} · {Math.floor(block.seconds / 60)} min {block.seconds % 60 ? "30 s" : ""}</h4>
            <Trend {...block} />
            <div><span>Wysokość {Math.round(100 * last.pitch / last.total)}%</span> · <span>Rytm {Math.round(100 * last.rhythm / last.total)}%</span> · <span>Tempo {Math.round(last.tempo * 100)}%</span></div>
            <p>Opanowane tempo: {block.mastered ? `${Math.round(block.mastered * 100)}%` : "jeszcze nieustalone"}</p>
            <button onClick={() => start(block)}>Ćwicz</button>
          </article>;
        })}</div>
      </>}
  </section>;
}
