import type { RiffInstrument } from "./riffs";

export type ExerciseResume = {
  instrument: RiffInstrument;
  tempo: number;
  muted: string[];
  solo: string[];
  guide: boolean;
};

function key(project: string, fragment: string) {
  return `song2me:exercise:v1:${JSON.stringify([project, fragment])}`;
}

export function readExercise(project: string, fragment: string): ExerciseResume | null {
  try {
    const saved: Partial<ExerciseResume> | null = JSON.parse(localStorage.getItem(key(project, fragment)) ?? "null");
    if (saved && (saved.instrument === "bass" || saved.instrument === "guitar") &&
        typeof saved.tempo === "number" && [1, 0.9, 0.75, 0.6].includes(saved.tempo) &&
        typeof saved.guide === "boolean" &&
        Array.isArray(saved.muted) && saved.muted.every((id) => typeof id === "string") &&
        Array.isArray(saved.solo) && saved.solo.every((id) => typeof id === "string")) {
      return { instrument: saved.instrument, tempo: saved.tempo, muted: saved.muted, solo: saved.solo, guide: saved.guide };
    }
  } catch { /* The browser may disable storage, or the entry may be invalid. */ }
  return null;
}

export function storeExercise(project: string, fragment: string, settings: ExerciseResume) {
  try {
    const storageKey = key(project, fragment);
    const value = JSON.stringify(settings);
    if (localStorage.getItem(storageKey) === value) return false;
    localStorage.setItem(storageKey, value);
    return true;
  } catch { return false; }
}

export function removeExercise(project: string, fragment: string) {
  try { localStorage.removeItem(key(project, fragment)); }
  catch { /* Playback is independent of browser storage. */ }
}
