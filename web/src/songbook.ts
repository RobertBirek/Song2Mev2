import type { LyricWord } from "./KaraokePanel";
import { transpose, type Harmony } from "./harmony";

type Marker = { time: number; chord: string; sound: string; index: number };
type Cell = { word?: LyricWord; markers: Marker[]; time: number };
export type Sheet = { lines: Cell[][]; markers: Marker[]; cells: Cell[]; ends: { time: number }[] };

export function arrange(words: LyricWord[], changes: Harmony["changes"], semitones: number, capo: number): Sheet {
  const markers = changes.filter(c => c.time >= 0).sort((a, b) => a.time - b.time)
    .map(({ time, chord }, index) => ({
      time, index, sound: transpose(chord, semitones), chord: transpose(chord, semitones - capo),
    }));
  const lines: Cell[][] = [];
  let cursor = 0;
  let lastLine: number | undefined;
  function instrumental(until: number) {
    while (cursor < markers.length && markers[cursor].time < until) {
      const marker = markers[cursor++];
      if (!lines.length || lastLine !== undefined || lines.at(-1)!.length === 8) lines.push([]);
      lines.at(-1)!.push({ time: marker.time, markers: [marker] });
      lastLine = undefined;
    }
  }
  const sorted = words.filter(w => w.text.trim() && w.start >= 0).sort((a, b) => a.start - b.start);
  sorted.forEach((word, i) => {
    // Keep pickups close to the syllable, but preserve instrumental passages.
    instrumental(word.start - 0.18);
    if (word.line !== lastLine) lines.push([]);
    lastLine = word.line;
    const cell: Cell = { word, markers: [], time: word.start };
    const end = Math.min(word.end, sorted[i + 1]?.start ?? Infinity);
    while (cursor < markers.length && (markers[cursor].time <= word.start || markers[cursor].time < end)) {
      const marker = markers[cursor++];
      cell.markers.push(marker);
    }
    lines.at(-1)!.push(cell);
  });
  instrumental(Infinity);
  const cells = lines.flat();
  // Prefix maxima let us find the first still-active lyric, even for overlapping voices.
  let latestEnd = 0;
  const ends = cells.map(cell => {
    latestEnd = Math.max(latestEnd, cell.word?.end ?? 0);
    return { time: latestEnd };
  });
  return { lines, markers, cells, ends };
}

export function currentIndex(items: { time: number }[], time: number) {
  let low = 0, high = items.length;
  while (low < high) {
    const mid = (low + high) >>> 1;
    if (items[mid].time <= time) low = mid + 1;
    else high = mid;
  }
  return low - 1;
}
