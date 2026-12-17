import type { LyricWord } from "./KaraokePanel";
import { transpose, type Harmony } from "./harmony";

type Marker = { time: number; chord: string; sound: string; index: number };
type Segment = { text: string; markers: Marker[]; offset: number; time: number };
type Cell = { word?: LyricWord; markers: Marker[]; time: number; parts: Segment[] };
export type Sheet = { lines: Cell[][]; markers: Marker[]; cells: Cell[]; ends: { time: number }[] };

const graphemes = new Intl.Segmenter("pl", { granularity: "grapheme" });

// Only word boundaries are measured. Estimate equal syllable durations without
// changing the recorded times or splitting a grapheme or Polish digraph.
export function segments(text: string, start: number, end: number, markers: Marker[]): Segment[] {
  const letters = Array.from(graphemes.segment(text));
  const offsets = [0];
  let previous = -1;
  for (let i = 0; i < letters.length; i++) {
    if (!/^[aąeęioóuy]/iu.test(letters[i].segment.normalize())) continue;
    if (previous >= 0 && i > previous + 1 && end > start) {
      let cut = i - 1;
      if (cut > previous + 1 && /^(ch|cz|dz|dź|dż|rz|sz)$/iu.test(letters[cut - 1].segment + letters[cut].segment)) cut--;
      offsets.push(letters[cut].index);
    }
    previous = i;
  }
  const parts: Segment[] = offsets.map((offset, i) => ({
    offset, text: text.slice(offset, offsets[i + 1]), markers: [],
    time: start + (end - start) * i / offsets.length,
  }));
  let minimum = 0;
  for (const [i, marker] of markers.entries()) {
    const nearest = end > start ? Math.round((marker.time - start) * parts.length / (end - start)) : 0;
    // Reserve room for later changes when the word has enough syllables.
    const distinct = markers.length <= parts.length;
    const maximum = distinct ? parts.length - markers.length + i : parts.length - 1;
    const index = Math.max(minimum, Math.min(maximum, nearest));
    parts[index].markers.push(marker);
    if (distinct) minimum = index + 1;
  }
  return parts;
}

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
      lines.at(-1)!.push({ time: marker.time, markers: [marker], parts: segments("", marker.time, marker.time, [marker]) });
      lastLine = undefined;
    }
  }
  const sorted = words.filter(w => w.text.trim() && w.start >= 0).sort((a, b) => a.start - b.start);
  sorted.forEach((word, i) => {
    // Keep pickups close to the syllable, but preserve instrumental passages.
    instrumental((Math.round(word.start * 1000) - 180) / 1000);
    if (word.line !== lastLine) lines.push([]);
    lastLine = word.line;
    const cell: Cell = { word, markers: [], time: word.start, parts: [] };
    const end = Math.min(word.end, sorted[i + 1]?.start ?? Infinity);
    while (cursor < markers.length && (markers[cursor].time <= word.start || markers[cursor].time < end)) {
      const marker = markers[cursor++];
      cell.markers.push(marker);
    }
    cell.parts = segments(word.text, word.start, end, cell.markers);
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
