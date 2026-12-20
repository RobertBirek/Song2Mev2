import { useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";
import { removeDraft, writeDraft, type DraftScope, type LocalDraft } from "./draftStorage";

// Keep edits in this tab across panel unmounts and song changes. A PUT can
// finish after the editor has closed, or after the next edit to the same song.
export function useProjectDrafts<T>(project: string | undefined, area: (project: string) => DraftScope<T>) {
  const [drafts, setDrafts] = useState(() => new Map<string, LocalDraft<T>>());
  // The deletion listener is installed once, before any project is opened.
  const latest = useRef(drafts);
  useLayoutEffect(() => { latest.current = drafts; }, [drafts]);
  const [pending, setPending] = useState(new Set<string>());
  const scope = useMemo(() => area(project ?? ""), [area, project]);
  const current = project ? drafts.get(project) : undefined;
  const restore = useCallback((draft: LocalDraft<T>) => {
    if (project) setDrafts(previous => new Map(previous).set(project, draft));
  }, [project]);
  const edit = useCallback((value: T) => {
    if (project) restore(writeDraft(scope, value, current));
  }, [project, scope, current, restore]);
  const discard = useCallback((id: string, version?: LocalDraft<T>) => {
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
      if (current && current.value === value) {
        removeDraft(current.key);
        discard(project, current);
      }
    } finally {
      setPending(previous => {
        const next = new Set(previous);
        next.delete(project);
        return next;
      });
    }
  }, [project, current, discard]);
  return {
    value: current?.value, saving: !!project && pending.has(project),
    recovery: { scope, current, restore },
    dirty: drafts.size > 0, edit, save,
    removeProject(id: string) {
      const draft = latest.current.get(id);
      discard(id);
      return draft?.key ? undefined : draft?.value;
    },
  };
}

export type ProjectDraft<T> = ReturnType<typeof useProjectDrafts<T>>;
