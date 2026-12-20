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

const coachTempos = [.6, .7, .8, .9, 1];
// The coach also records 70% and 80%, which the mixer's manual selector cannot restore.
const mixerTempos = [.6, .75, .9, 1];

export function nextTempo(tempo: number, score: Result, hasSignal: boolean) {
  if (!hasSignal || !score.total) return tempo;
  const percent = 100 * Math.min(score.pitch, score.rhythm) / score.total;
  if (percent > 90) return coachTempos.find(value => value > tempo) ?? 1;
  if (percent < 70) return coachTempos.filter(value => value < tempo).at(-1) ?? .6;
  return tempo;
}

export const resultPrefix = "song2me:riff-results:v1:";

function prefix(project: string, fragment?: string) {
  const root = `${resultPrefix}${encodeURIComponent(project)}:`;
  return fragment === undefined ? root : `${root}${encodeURIComponent(fragment)}:`;
}

export function resultKey(project: string, fragment: string | null, instrument: string, start: number, end: number) {
  return `${prefix(project, fragment ?? "")}${instrument}:${start}:${end}`;
}

export function readResults(key: string): Result[] {
  try {
    const data = JSON.parse(localStorage.getItem(key) ?? "[]");
    if (!Array.isArray(data)) return [];
    const seen = new Set<string>();
    return data.filter(r => r && typeof r.id === "string" && r.id.trim() &&
      Number.isSafeInteger(r.date) && r.date > 0 && (mixerTempos.includes(r.tempo) || coachTempos.includes(r.tempo)) &&
      Number.isInteger(r.semitones) && Math.abs(r.semitones) <= 6 &&
      Number.isSafeInteger(r.total) && r.total > 0 &&
      [r.pitch, r.rhythm].every(n => Number.isInteger(n) && n >= 0 && n <= r.total))
      .sort((a, b) => b.date - a.date)
      .filter(r => {
        if (seen.has(r.id)) return false;
        seen.add(r.id);
        return true;
      }).slice(0, 30);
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
export type PracticeBlock = PracticeEntry & { seconds: number; mastered: number; tempo: number };

export function hasResults(project: string) {
  try { return Object.keys(localStorage).some(key => key.startsWith(prefix(project))); }
  catch { return false; }
}

export function dailyPlan(entries: PracticeEntry[]): PracticeBlock[] {
  const score = (r: Result) => Math.min(r.pitch, r.rhythm) / r.total;
  // Old results don't record signal quality. A pair of zeros may simply be silence.
  const selected = entries.map(e => ({ ...e, results: e.results.filter(r => r.pitch || r.rhythm) }))
    .filter(e => e.results.length).sort((a, b) =>
      score(a.results[0]) - score(b.results[0]) || a.results[0].date - b.results[0].date).slice(0, 3);
  return selected.map(entry => {
    const last = entry.results[0];
    const samePart = (r: Result) => r.total === last.total && r.semitones === last.semitones;
    const masteredAt = entry.results.map((r, i) => {
      const previous = entry.results[i + 1];
      return previous?.tempo === r.tempo && samePart(previous) && samePart(r) &&
        score(previous) > .9 && score(r) > .9 ? r.tempo : 0;
    });
    const tempo = masteredAt[0] ? mixerTempos.find(t => t > last.tempo) ?? 1
      : mixerTempos.filter(t => t < last.tempo || (t === last.tempo && score(last) >= .7)).at(-1) ?? .6;
    const results = entry.results.filter(r => samePart(r) && r.tempo === last.tempo);
    return { ...entry, results, tempo, mastered: Math.max(...masteredAt), seconds: 900 / selected.length };
  });
}
