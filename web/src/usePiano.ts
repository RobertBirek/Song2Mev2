import { useEffect, useRef, useState } from "react";
import { analyze, archive, arrangements, voices, type Score, type Variant, type Detection } from "./piano";
import type { Bounds } from "./riffs";

type Job = Bounds & {
  id: string;
  engine: "basic" | "crnn";
  version?: string;
  status: string;
  progress: number;
  error?: string;
  created: string;
  saved: number;
  cancel: number;
};
type Revision = { analysis: string; variant: Variant; revision: number; created: string };
type Selection = { id: string; variant: Variant; revision: number };
type Request = (path: string, init?: RequestInit) => Promise<Response>;
const headers = { "Content-Type": "application/json", "X-Song2Me-Request": "1" };
const initial: Selection = { id: "", variant: "medium", revision: 0 };

export function usePiano(
  project: string,
  request: Request,
  audio: AudioBuffer | undefined,
  drums: AudioBuffer | undefined,
  reset: () => void,
  version = "sssss",
) {
  const path = "/api/projects/" + project + "/piano";
  const [jobs, jobList] = useState<Job[]>([]),
    [history, revisions] = useState<Revision[]>([]);
  const [selected, choose] = useState(initial),
    [legacy, old] = useState<Score | null>(null);
  const [score, show] = useState<Score | null>(null),
    [dirty, mark] = useState(false);
  const [conflict, stale] = useState(false);
  const [message, tell] = useState(""),
    [busy, working] = useState(true);
  const [past, back] = useState<Score[]>([]),
    [future, ahead] = useState<Score[]>([]);
  const running = useRef<AbortController | null>(null);
  const pending = jobs.find((j) => ["queued", "running"].includes(j.status));
  const available = jobs.filter((j) => j.saved);
  const alternatives = history.filter((h) => h.analysis === selected.id && h.variant === selected.variant);
  const latest = alternatives[0]?.revision ?? 0;

  function replace(s: Score | null, value: Selection) {
    reset();
    stale(false);
    show(s);
    choose(value);
    mark(false);
    back([]);
    ahead([]);
    tell("");
  }
  async function refresh() {
    const [list, scores]: [Job[], Revision[]] = (await Promise.all(
      ["/analyses", "/scores"].map(async (suffix) => (await request(path + suffix)).json()),
    )) as [Job[], Revision[]];
    jobList(list);
    revisions(scores);
    return list;
  }
  async function load(id: string, variant: Variant, revision?: number) {
    const url = path + "/scores/" + id + "/" + variant + (revision ? "?revision=" + revision : "");
    return (await request(url)).json() as Promise<{ revision: number; score: Score }>;
  }
  async function open(id: string, variant: Variant = "medium", revision?: number) {
    if (dirty && !confirm("Porzucić niezapisane zmiany?")) return;
    if (!id) {
      replace(legacy, initial);
      return;
    }
    working(true);
    try {
      const data = await load(id, variant, revision);
      if (data.revision > (history.find((h) => h.analysis === id && h.variant === variant)?.revision ?? 0))
        await refresh();
      replace(data.score, { id, variant, revision: data.revision });
    } catch (e) {
      tell(String(e));
    } finally {
      working(false);
    }
  }
  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const [data, list] = await Promise.all([request(path + "-score").then((r) => r.json()), refresh()]);
        if (!live) return;
        const archived = data ? archive(data) : null;
        old(archived);
        const best =
          list.find((j) => j.saved && (j.version ?? "sssss") === version && j.start === 0 && (!audio || j.end >= audio.duration - 0.01)) ??
          list.find((j) => j.saved);
        if (best) await open(best.id);
        else replace(archived, initial);
        if (list[0]?.status === "failed") tell(list[0].error ?? "Błąd analizy");
      } catch (e) {
        if (live) tell(String(e));
      } finally {
        if (live) working(false);
      }
    })();
    return () => {
      live = false;
      running.current?.abort();
    };
  }, [project, request]);
  useEffect(() => {
    if (!pending) return;
    let live = true,
      timer = 0;
    async function poll() {
      try {
        const list: Job[] = await (await request(path + "/analyses")).json();
        if (!live) return;
        const current = list.find((j) => j.id === pending?.id);
        jobList(list);
        if (current?.status === "failed") tell(current.error ?? "Błąd analizy");
        else if (current?.status === "cancelled") tell("Anulowano analizę.");
        else if (current?.status === "ready") tell("Analiza gotowa.");
      } catch (e) {
        if (live) tell("Nie można sprawdzić postępu. Ponawiam połączenie…");
      }
      if (live) timer = window.setTimeout(poll, 1800);
    }
    timer = window.setTimeout(poll, 1200);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [pending?.id, path, request]);

  async function materialize(range: Bounds, job?: Job) {
    if (!audio || running.current) return;
    if (dirty && !confirm("Otworzyć nową wersję i porzucić niezapisane zmiany?")) return;
    const control = new AbortController(),
      signal = control.signal;
    running.current = control;
    working(true);
    tell("Przygotowuję nuty…");
    try {
      const raw: Detection = job
        ? await (await request(path + "/analyses/" + job.id, { signal })).json()
        : await analyze(audio, range, signal, tell);
      const bundle = await arrangements(
        audio,
        drums,
        { start: range.start, end: range.end },
        { ...raw, engine: job?.engine ?? "basic" },
        signal,
      );
      signal.throwIfAborted();
      const res = await request(path + "/scores", {
        method: "POST",
        headers,
        signal,
        body: JSON.stringify({
          ...bundle,
          version: job?.version ?? version,
          ...(job ? { analysis: job.id } : { detected: raw }),
        }),
      });
      const { id } = await res.json();
      await refresh();

      replace(bundle.medium, { id, variant: "medium", revision: 1 });
      tell("Zapisano oba opracowania. Sprawdź metrum i oznaczone miejsca.");
    } catch (e) {
      tell(signal.aborted ? "Anulowano analizę." : String(e));
      if (!signal.aborted) await refresh().catch(() => {});
    } finally {
      running.current = null;
      working(false);
    }
  }
  const ready = jobs.find((j) => j.status === "ready" && !j.saved && (j.version ?? "sssss") === version);
  const attempted = useRef("");
  useEffect(() => {
    if (!ready || busy || dirty || !audio || attempted.current === ready.id ||
        ready !== jobs.find(j => (j.version ?? "sssss") === version)) return;
    attempted.current = ready.id;
    void materialize(ready, ready);
  }, [ready, busy, dirty, audio, jobs]);
  async function generate(range: Bounds, fast: boolean) {
    if (range.end <= range.start) return tell("Ustaw zakres A–B.");
    if (fast) return materialize(range);
    working(true);
    try {
      await request(path + "/analyses", { method: "POST", headers, body: JSON.stringify(version === "sssss" ? range : { ...range, version }) });
      await refresh();
      tell("Możesz zamknąć projekt. Wynik będzie dostępny po powrocie.");
    } catch (e) {
      tell(String(e));
    } finally {
      working(false);
    }
  }
  async function cancel() {
    if (running.current) {
      running.current.abort();
      return;
    }
    if (!pending) return;
    try {
      await request(path + "/analyses/" + pending.id, { method: "DELETE", headers });
      await refresh();
      tell("Anulowano analizę.");
    } catch (e) {
      tell(String(e));
    }
  }
  function edit(next: Score) {
    if (!score || busy) return;
    back([...past.slice(-39), score]);
    ahead([]);
    show(next);
    mark(true);
    tell("");
  }
  function undo() {
    if (!score || !past.length) return;
    ahead([...future, score]);
    show(past.at(-1)!);
    back(past.slice(0, -1));
    mark(true);
  }
  function redo() {
    if (!score || !future.length) return;
    back([...past, score]);
    show(future.at(-1)!);
    ahead(future.slice(0, -1));
    mark(true);
  }
  async function save() {
    if (!score || busy) return;
    working(true);
    try {
      if (!selected.id) {
        // A legacy-only project retains its old save path. Once v2 exists
        // the original is displayed as an immutable reference.
        if (available.length || !confirm("Zapisać poprawki do starej partytury?")) return;
        await request(path + "-score", { method: "PUT", headers, body: JSON.stringify(score) });
        old(score);
      } else {
        const data = { ...score, notes: voices(score.notes.map((n) => ({ ...n }))) };
        const response = await request(path + "/scores/" + selected.id + "/" + selected.variant, {
          method: "PUT",
          headers,
          body: JSON.stringify({ revision: latest, score: data }),
        });
        const { revision } = await response.json();
        choose({ ...selected, revision });
        show(data);
        await refresh();
      }
      tell("Zapisano partyturę.");
      mark(false);
    } catch (e) {
      if (e instanceof Error && "status" in e && e.status === 409) stale(true);
      tell(String(e));
    } finally {
      working(false);
    }
  }
  async function applyFragment(target: Selection) {
    if (!score || !selected.id || dirty) return;
    working(true);
    try {
      const base = await load(target.id, selected.variant);
      const s = base.score;
      if (s.start > score.start || s.end < score.end) throw Error("Fragment leży poza zakresem partytury.");
      const outside = (n: { time: number }) => n.time < score.start || n.time >= score.end;
      const merged = {
        ...s,
        notes: [...s.notes.filter(outside), ...score.notes.map((n) => ({ ...n, id: crypto.randomUUID() }))].sort(
          (a, b) => a.time - b.time,
        ),
        pedals: [...s.pedals.filter(outside), ...score.pedals],
        flags: [...s.flags.filter(outside), ...score.flags],
      };
      replace(merged, { id: target.id, variant: selected.variant, revision: base.revision });
      back([s]);
      mark(true);
      tell("Podmieniono uderzenia w A–B. Sprawdź i zapisz nową wersję.");
    } catch (e) {
      tell(String(e));
    } finally {
      working(false);
    }
  }
  return {
    score,
    selected,
    conflict,
    alternatives,
    latest,
    available,
    legacy,
    dirty,
    message,
    busy,
    pending,
    ready,
    running: !!running.current,
    readOnly: !selected.id && available.length > 0,
    canUndo: !!past.length,
    canRedo: !!future.length,
    open,
    generate,
    cancel,
    materialize,
    edit,
    undo,
    redo,
    save,
    applyFragment,
    tell,
  };
}
