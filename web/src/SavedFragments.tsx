import { useEffect, useMemo, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import { IconButton } from "./IconButton";
import { SectionsPanel } from "./SectionsPanel";
import type { Buffers } from "./audio";
import type { Rhythm } from "./beat";
import type { Section } from "./sections";
import type { RiffInstrument } from "./riffs";
import { readExercise, removeExercise } from "./practiceResume";
import type { ExerciseResume } from "./practiceResume";

type Bounds = { start: number; end: number };
export type Fragment = Bounds & { id: string; name: string };
type Props = {
  projectId: string;
  buffers: Buffers;
  rhythm: Rhythm;
  onSection: (section: Section) => void;
  startSession?: (parts: Section[], instrument: RiffInstrument | null) => void;
  bounds: Bounds;
  duration: number;
  request: (path: string, init?: RequestInit) => Promise<Response>;
  onSelect: (fragment: Fragment) => void;
  onResume: (fragment: Fragment, settings: ExerciseResume) => void;
  exerciseVersion: number;
  resumeBusy: boolean;
  onSaved?: (fragment: Fragment) => void;
  onDeleted?: (id: string) => void;
  formatTime: (seconds: number) => string;
};

const mutation = { "X-Song2Me-Request": "1" };

export function SavedFragments({ projectId, buffers, rhythm, onSection, startSession, bounds, duration, request, onSelect, onSaved,
  onDeleted, onResume, exerciseVersion, resumeBusy, formatTime }: Props) {
  const details = useRef<HTMLDetailsElement>(null);
  const [opened, setOpened] = useState(false);
  const [fragments, setFragments] = useState<Fragment[] | null>(null);
  const [draft, setDraft] = useState({ name: "" });
  const { name } = draft;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const mounted = useRef(false);
  const path = `/api/projects/${projectId}/fragments`;
  const valid = ({ start, end }: Bounds) => start >= 0 && end <= duration && end - start >= 0.05;
  const loaded = fragments !== null;
  const exercises = useMemo(() => new Map(fragments?.map(({ id }) => [id, readExercise(projectId, id)])),
    [fragments, projectId, exerciseVersion]);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  useEffect(() => {
    if (!opened || loaded) return;
    const controller = new AbortController();
    setError("");
    void request(path, { signal: controller.signal })
      .then((response) => response.json())
      .then((items: Fragment[]) => { if (!controller.signal.aborted) setFragments(items); })
      .catch(() => { if (!controller.signal.aborted) setError("Nie udało się wczytać zapisanych fragmentów."); });
    return () => controller.abort();
  }, [opened, loaded, path, request]);

  async function change(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await action(); }
    catch (problem) { setError(problem instanceof Error ? problem.message : "Operacja nie powiodła się."); }
    finally { setBusy(false); }
  }

  return <>
    <SectionsPanel key={`${rhythm.bpm}:${rhythm.beats}:${rhythm.anchor}:${JSON.stringify(rhythm.changes)}:${Object.keys(buffers).length}`}
      buffers={buffers} rhythm={rhythm} formatTime={formatTime} startSession={startSession} onSelect={(section) => {
        onSection(section);
        setDraft({ name: section.name });
        details.current!.open = true;
      }} />
    <details ref={details} className="saved-fragments" onToggle={(event) => setOpened(event.currentTarget.open)}>
    <summary>Zapisane fragmenty</summary>
    <form onSubmit={(event) => {
      event.preventDefault();
      if (busy || !fragments || !name.trim() || !valid(bounds)) return;
      void change(async () => {
        const result = await request(path, {
          method: "POST", headers: { ...mutation, "Content-Type": "application/json" },
          body: JSON.stringify({ ...bounds, name: name.trim() }),
        });
        const saved: Fragment = await result.json();
        setFragments((items) => [...(items ?? []), saved].sort((a, b) => a.start - b.start));
        setDraft(current => current === draft ? { name: "" } : current);
        if (mounted.current) onSaved?.(saved);
      });
    }}>
      <label>Nazwa fragmentu <input value={name} onChange={(event) => setDraft({ name: event.target.value })} maxLength={80} required /></label>
      <span>{formatTime(bounds.start)}–{formatTime(bounds.end)}</span>
      <button disabled={busy || !fragments || !name.trim() || !valid(bounds)}>Zapisz fragment A–B</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {!loaded && !error && <p role="status">Wczytywanie fragmentów…</p>}
    {fragments?.length === 0 && <p>Ustaw A i B w mikserze, aby zapisać pierwszy fragment.</p>}
    {fragments && fragments.length > 0 && <ul>
      {fragments.map((fragment) => {
        const exercise = exercises.get(fragment.id);
        return <li key={fragment.id}>
          <button type="button" disabled={!valid(fragment)} onClick={() => onSelect(fragment)}>{fragment.name}</button>
          <span>{formatTime(fragment.start)}–{formatTime(fragment.end)}</span>
          {exercise && <button type="button" aria-label={`Wznów ćwiczenie: ${fragment.name}`}
            disabled={busy || resumeBusy || !valid(fragment)} onClick={() => onResume(fragment, exercise)}>Wznów ćwiczenie</button>}
          <IconButton icon={Trash2} disabled={busy} label={`Usuń fragment: ${fragment.name}`}
            onClick={() => void change(async () => {
              await request(`${path}/${fragment.id}`, { method: "DELETE", headers: mutation });
              removeExercise(projectId, fragment.id);
              setFragments((items) => items?.filter((item) => item.id !== fragment.id) ?? []);
              if (mounted.current) onDeleted?.(fragment.id);
            })} />
        </li>;
      })}
    </ul>}
    </details>
  </>;
}
