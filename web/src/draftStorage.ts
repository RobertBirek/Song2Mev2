import { chordNames, editableChords, type Harmony } from "./harmony";
import type { LyricWord } from "./KaraokePanel";
import { gridFor, riffDraftKey, validRiffNote, type Bounds, type RiffDraft, type RiffInstrument } from "./riffs";

export type DraftScope<T> = {
  prefix: string;
  name: string;
  valid: (value: unknown) => value is T;
  preview: (value: T) => string;
};

// Only key identifies this exact value for a PUT. A memory-only edit may
// supersede a previous copy on the next successful local write.
export type LocalDraft<T> = { value: T; key?: string; previousKey?: string; problem?: string };
type StoredDraft<T> = { value: T; key: string; updated: number };

function projectPrefix(project: string) {
  return `song2me:draft:v1:${encodeURIComponent(project)}:`;
}

export function lyricDrafts(project: string): DraftScope<LyricWord[]> {
  return {
    prefix: projectPrefix(project) + "lyrics:",
    name: "tekstu",
    valid: (value): value is LyricWord[] => Array.isArray(value) && value.length <= 5000 &&
      value.every(word => word && typeof word.text === "string" && word.text.length <= 200 &&
        Number.isSafeInteger(word.line) && word.line >= 0 &&
        Number.isFinite(word.start) && Number.isFinite(word.end) && word.start >= 0 && word.end >= 0),
    preview: words => `Słowa: ${words.length} · ${words.slice(0, 4).map(w => w.text).join(" ").slice(0, 60)}`,
  };
}

export function harmonyDrafts(project: string): DraftScope<Harmony> {
  return {
    prefix: projectPrefix(project) + "harmony:",
    name: "akordów",
    valid: (value): value is Harmony => {
      const harmony = value as Harmony | null;
      return !!harmony && (harmony.key === "" || chordNames.includes(harmony.key)) &&
        typeof harmony.uncertain === "boolean" && Array.isArray(harmony.changes) &&
        harmony.changes.length <= 1200 && harmony.changes.every(item => item &&
          Number.isFinite(item.time) && item.time >= 0 && (item.chord === "" || editableChords.includes(item.chord)));
    },
    preview: h => `Tonacja: ${h.key || "—"} · Akordy: ${h.changes.length} · ${h.changes.slice(0, 4).map(c => c.chord || "—").join(" ")}`,
  };
}

export const riffPrefix = (project: string) => projectPrefix(project) + "riff:";

export function riffScope(project: string, bounds: Bounds, instrument: RiffInstrument, fragment: string | null): DraftScope<RiffDraft> {
  const full = fragment === "full";
  return {
    prefix: riffPrefix(project) + riffDraftKey(project, bounds, instrument, fragment) + ":",
    name: "tabulatury",
    valid: (value): value is RiffDraft => {
      const draft = value as RiffDraft | null;
      if (!draft || !Array.isArray(draft.notes) || draft.notes.length > (full ? 20000 : 600) ||
        !draft.notes.every(note => note && Number.isFinite(note.duration) && note.duration <= 30 &&
          validRiffNote(note, bounds, instrument))) return false;
      const { rhythm } = draft;
      if (rhythm === undefined) return true;
      if (full || !rhythm || !Number.isFinite(rhythm.bpm) || !Number.isFinite(rhythm.firstBar) ||
        ![2, 3, 4].includes(rhythm.beats) || ![2, 4].includes(rhythm.division) ||
        !Array.isArray(rhythm.corrections) || rhythm.corrections.length !== draft.notes.length) return false;
      const grid = gridFor(rhythm, bounds);
      return !!grid && rhythm.corrections.every(c => c === null || (Number.isInteger(c.start) &&
        Number.isInteger(c.length) && c.length > 0 && c.start >= grid.first && c.start + c.length <= grid.last));
    },
    preview: ({ notes }) => `Nuty: ${notes.length}${notes.length ? ` · MIDI: ${notes.slice(0, 4).map(n => n.pitch).join(", ")}` : ""}`,
  };
}

// A PUT can complete after the panel has closed. Report any failed removal
// alongside that specific copy the next time it appears in this tab.
const failedRemovals = new Set<string>();

export function removeDraft(key: string | undefined) {
  if (!key) return true;
  try {
    localStorage.removeItem(key);
    failedRemovals.delete(key);
    return true;
  } catch {
    failedRemovals.add(key);
    return false;
  }
}

// Capture the immutable keys before DELETE. The same snapshot can be stored
// with an unconfirmed deletion and checked after a reload.
export function snapshotProjectDrafts(project: string) {
  try {
    const prefix = projectPrefix(project);
    return JSON.stringify(Object.keys(localStorage).filter(key => key.startsWith(prefix)));
  } catch { return null; }
}

export function clearProjectDrafts(project: string, snapshot: string | null) {
  if (snapshot === "1") return true; // Older deletion checks recorded no draft keys.
  if (!snapshot) return false;
  try {
    const keys: unknown = JSON.parse(snapshot);
    const prefix = projectPrefix(project);
    if (!Array.isArray(keys) || !keys.every(key => typeof key === "string" && key.startsWith(prefix))) return false;
    let cleared = true;
    for (const key of keys) if (!removeDraft(key)) cleared = false;
    return cleared;
  } catch { return false; }
}

// Immutable keys make a late PUT or a discard in another tab harmless. Keep
// the previous copy until the new one is durable, even when storage is full.
export function writeDraft<T>(scope: DraftScope<T>, value: T, previous?: LocalDraft<T>): LocalDraft<T> {
  const previousKey = previous?.key ?? previous?.previousKey;
  if (!scope.valid(value)) return { value, previousKey, problem: "Popraw dane szkicu. Ostatnie zmiany są tylko w tej karcie." };
  try {
    const key = scope.prefix + crypto.randomUUID();
    localStorage.setItem(key, JSON.stringify({ key, updated: Date.now(), value }));
    return { value, key, problem: removeDraft(previousKey) ? undefined : "Nie udało się usunąć poprzedniej kopii szkicu." };
  } catch {
    return { value, previousKey, problem: "Brak dostępu lub miejsca w pamięci przeglądarki. Ostatnie zmiany są tylko w tej karcie." };
  }
}

function parseDraft<T>(scope: DraftScope<T>, key: string, raw: string): StoredDraft<T> | undefined {
  try {
    const draft = JSON.parse(raw);
    if (draft?.key === key && Number.isSafeInteger(draft.updated) && draft.updated > 0 && scope.valid(draft.value)) {
      return { key, updated: draft.updated, value: draft.value };
    }
  } catch { /* Skip just this entry if its JSON is damaged. */ }
}

export function readDrafts<T>(scope: DraftScope<T>) {
  const copies: StoredDraft<T>[] = [];
  let problem = "";
  try {
    for (const key of Object.keys(localStorage)) {
      if (!key.startsWith(scope.prefix)) continue;
      const raw = localStorage.getItem(key);
      if (raw === null) continue;
      const copy = parseDraft(scope, key, raw);
      if (!copy) problem = `Pominięto uszkodzony szkic ${scope.name}.`;
      else {
        copies.push(copy);
        if (failedRemovals.has(key)) problem = "Nie udało się usunąć szkicu z pamięci przeglądarki.";
      }
    }
  } catch { problem = "Nie można odczytać szkiców z pamięci przeglądarki."; }
  return { copies: copies.sort((a, b) => b.updated - a.updated), problem };
}

export type RiffDraftRange = Bounds & { instrument: RiffInstrument };

// Unnamed A–B ranges have no entry in SavedFragments. Keep the original
// floating-point boundaries from the key; even the seek slider rounds them.
export function readRiffRanges(project: string, duration: number, current: string, active: Iterable<string>) {
  const ranges = new Map<string, RiffDraftRange>();
  const prefix = riffPrefix(project);
  function add(id: string, key?: string) {
    if (id === current || ranges.has(id)) return;
    try {
      const [, start, end, instrument] = JSON.parse(id);
      if ((instrument !== "bass" && instrument !== "guitar") ||
        !Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end > duration ||
        end - start < 0.05 || end - start > 30.000001) return;
      const range = { start, end, instrument };
      if (id !== riffDraftKey(project, range, instrument, null)) return;
      if (key) {
        const raw = localStorage.getItem(key);
        if (!raw || !parseDraft(riffScope(project, range, instrument, null), key, raw)) return;
      }
      ranges.set(id, range);
    } catch { /* A damaged key must not hide other ranges. */ }
  }
  for (const id of active) add(id);
  try {
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith(prefix)) add(key.slice(prefix.length, key.lastIndexOf(":")), key);
    }
  } catch { /* DraftNotice reports unavailable storage. Keep this tab's ranges. */ }
  return ranges;
}
