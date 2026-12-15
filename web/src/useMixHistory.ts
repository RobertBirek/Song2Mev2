import { useRef, useState } from "react";
import type { Mix } from "./audio";

type History = { entries: Mix[]; index: number; saved: Mix | null };
const empty: History = { entries: [], index: -1, saved: null };

export function useMixHistory() {
  const [history, setHistory] = useState(empty);
  const { entries, index, saved } = history;
  const mix = entries[index] ?? null;
  const dragging = useRef(false);
  const coalesce = useRef(false);

  function reset(value: Mix | null, unsaved = false) {
    dragging.current = coalesce.current = false;
    setHistory(value ? { entries: [value], index: 0, saved: unsaved ? null : value } : empty);
  }

  function edit(value: Mix) {
    if (value === mix) return;
    const replace = dragging.current && coalesce.current;
    coalesce.current = dragging.current;
    setHistory((state) => {
      const entries = state.entries.slice(0, state.index + (replace ? 0 : 1)).slice(-50);
      entries.push(value);
      return { ...state, entries, index: entries.length - 1 };
    });
  }

  function step(direction: -1 | 1) {
    const next = index + direction;
    if (!entries[next]) return null;
    coalesce.current = false;
    setHistory({ ...history, index: next });
    return entries[next];
  }

  return {
    mix, dirty: mix !== saved, reset, edit, step,
    canUndo: index > 0, canRedo: index + 1 < entries.length,
    markSaved: (value: Mix) => setHistory((state) => ({ ...state, saved: value })),
    beginDrag: () => { dragging.current = true; coalesce.current = false; },
    endDrag: () => { dragging.current = false; },
  };
}
