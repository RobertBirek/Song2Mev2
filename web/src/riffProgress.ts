import type { Attack } from "./riffCoach.worker";
import type { RiffInstrument, RiffNote } from "./riffs";
import type { Fragment } from "./SavedFragments";

export function assess(notes: RiffNote[], attacks: Attack[], start: number, tempo: number, semitones: number, shift: number) {
  // Split neighbouring onset windows at their midpoint so an attack cannot count twice.
  const targets = notes.map(note => (note.time - start) / tempo);
  return notes.map((note, i) => {
    const target = targets[i];
    const left = Math.max(target - 0.25, i ? (target + targets[i - 1]) / 2 : -Infinity);
    const right = Math.min(target + 0.25, i + 1 < notes.length ? (target + targets[i + 1]) / 2 : Infinity);
    const offset = shift / 1000;
    const match = attacks.filter(a => a.time + offset >= left && a.time + offset < right)
      .sort((a, b) => Math.abs(a.time + offset - target) - Math.abs(b.time + offset - target))[0];
    return match && { delta: match.pitch - note.pitch - semitones, ms: Math.round((match.time + offset - target) * 1000) };
  });
}

export type Result = {
  id: string; date: number; tempo: number; semitones: number; total: number; pitch: number; rhythm: number;
};

export function nextTempo(tempo: number, score: Result, hasSignal: boolean) {
  if (!hasSignal || !score.total) return tempo;
  const percent = 100 * Math.min(score.pitch, score.rhythm) / score.total;
  const levels = [.6, .7, .8, .9, 1];
  if (percent > 90) return levels.find(value => value > tempo) ?? 1;
  if (percent < 70) return levels.filter(value => value < tempo).at(-1) ?? .6;
  return tempo;
}

function prefix(project: string, fragment?: string) {
  const root = `song2me:riff-results:v1:${encodeURIComponent(project)}:`;
  return fragment === undefined ? root : `${root}${encodeURIComponent(fragment)}:`;
}

export function resultKey(project: string, fragment: string | null, instrument: string, start: number, end: number) {
  return `${prefix(project, fragment ?? "")}${instrument}:${start}:${end}`;
}

export function readResults(key: string): Result[] {
  try {
    const data = JSON.parse(localStorage.getItem(key) ?? "[]");
    if (Array.isArray(data)) return data.filter(r => r && typeof r.id === "string" &&
      [r.date, r.tempo, r.semitones, r.total, r.pitch, r.rhythm].every(Number.isFinite)).slice(0, 30);
  } catch { /* Local storage may be unavailable. */ }
  return [];
}

export function clearResults(project: string, fragment?: string) {
  try {
    const start = prefix(project, fragment);
    for (const key of Object.keys(localStorage)) if (key.startsWith(start)) localStorage.removeItem(key);
  } catch { /* Project deletion does not require local storage. */ }
}

export type PracticeEntry = {
  project: string; title: string; fragment: Fragment; instrument: RiffInstrument; results: Result[];
};
export type PracticeBlock = PracticeEntry & { seconds: number; mastered: number };

export function hasResults(project: string) {
  try { return Object.keys(localStorage).some(key => key.startsWith(prefix(project))); }
  catch { return false; }
}

export function dailyPlan(entries: PracticeEntry[]): PracticeBlock[] {
  const score = (r: Result) => Math.min(r.pitch, r.rhythm) / r.total;
  const selected = entries.filter(e => e.results.length).sort((a, b) =>
    score(a.results[0]) - score(b.results[0]) || a.results[0].date - b.results[0].date).slice(0, 3);
  return selected.map(entry => {
    let mastered = 0;
    entry.results.forEach((result, i) => {
      const previous = entry.results[i + 1];
      if (previous?.tempo === result.tempo && score(previous) > .9 && score(result) > .9)
        mastered = Math.max(mastered, result.tempo);
    });
    return { ...entry, mastered, seconds: 900 / selected.length };
  });
}
