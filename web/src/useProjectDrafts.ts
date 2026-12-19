import { useCallback, useState } from "react";

// Keep edits in this tab across panel unmounts and song changes. A PUT can
// finish after the editor has closed, or after the next edit to the same song.
export function useProjectDrafts<T>(project: string | undefined) {
  const [drafts, setDrafts] = useState(new Map<string, T>());
  const [pending, setPending] = useState(new Set<string>());
  const edit = useCallback((value: T) => {
    if (project) setDrafts(previous => new Map(previous).set(project, value));
  }, [project]);
  const discard = useCallback((id: string, version?: T) => {
    setDrafts(previous => {
      if (!previous.has(id) || (version !== undefined && previous.get(id) !== version)) return previous;
      const next = new Map(previous);
      next.delete(id);
      return next;
    });
  }, []);
  const save = useCallback(async (value: T, write: () => Promise<void>) => {
    if (!project) return;
    setPending(previous => new Set(previous).add(project));
    try {
      await write();
      discard(project, value);
    } finally {
      setPending(previous => {
        const next = new Set(previous);
        next.delete(project);
        return next;
      });
    }
  }, [project, discard]);
  return {
    value: project ? drafts.get(project) : undefined, saving: !!project && pending.has(project),
    dirty: drafts.size > 0, edit, save, discard,
  };
}

export type ProjectDraft<T> = ReturnType<typeof useProjectDrafts<T>>;
