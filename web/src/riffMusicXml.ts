import { riffTunings } from "./riffs";
import type { RiffInstrument } from "./riffs";

export type ScoreNote = { start: number; length: number; pitch: number; string: number; fret: number };
type Score = {
  bpm: number;
  beats: number;
  division: number;
  first: number;
  last: number;
  instrument: RiffInstrument;
  notes: ScoreNote[];
};
type Duration = { length: number; type: string; dotted: boolean };
type Segment = { start: number; end: number; note?: ScoreNote };

function pitchXml(pitch: number, tag: "pitch" | "staff-tuning") {
  const [step, sharp] = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"][pitch % 12];
  const prefix = tag === "pitch" ? "" : "tuning-";
  return `<${prefix}step>${step}</${prefix}step>${sharp ? `<${prefix}alter>1</${prefix}alter>` : ""}` +
    `<${prefix}octave>${Math.floor(pitch / 12) - 1}</${prefix}octave>`;
}

function notationDurations(division: number): Duration[] {
  return ([
    [4, "whole"], [3, "half", true], [2, "half"], [1.5, "quarter", true], [1, "quarter"],
    [0.75, "eighth", true], [0.5, "eighth"], [0.25, "16th"],
  ] as const).flatMap(([beats, type, dotted = false]) => {
    const length = beats * division;
    return Number.isInteger(length) ? [{ length, type, dotted }] : [];
  });
}

function noteXml(segment: Segment, staff: number, durations: Duration[], division: number, wholeBar: boolean) {
  const { start, end, note } = segment;
  if (!note && wholeBar) {
    return `<note><rest measure="yes"/><duration>${end - start}</duration><voice>${staff}</voice><staff>${staff}</staff></note>`;
  }
  const xml: string[] = [];
  let position = start;
  while (position < end) {
    const offbeat = ((position % division) + division) % division;
    const available = offbeat ? Math.min(end - position, division - offbeat) : end - position;
    const { length, type, dotted } = durations.find((duration) => duration.length <= available)!;
    const ties = [];
    if (note && position > note.start) ties.push("stop");
    if (note && position + length < note.start + note.length) ties.push("start");
    const technical = note && staff === 2
      ? `<technical><string>${note.string}</string><fret>${note.fret}</fret></technical>` : "";
    const notations = ties.length || technical
      ? `<notations>${ties.map((tie) => `<tied type="${tie}"/>`).join("")}${technical}</notations>` : "";
    xml.push(`<note>${note ? `<pitch>${pitchXml(note.pitch, "pitch")}</pitch>` : "<rest/>"}<duration>${length}</duration>` +
      ties.map((tie) => `<tie type="${tie}"/>`).join("") +
      `<voice>${staff}</voice><type>${type}</type>${dotted ? "<dot/>" : ""}<staff>${staff}</staff>${notations}</note>`);
    position += length;
  }
  return xml.join("");
}

function measureSegments(notes: ScoreNote[], start: number, end: number) {
  const segments: Segment[] = [];
  let position = start;
  for (const note of notes) {
    if (note.start >= end) break;
    const noteStart = Math.max(start, note.start);
    const noteEnd = Math.min(end, note.start + note.length);
    if (noteEnd <= noteStart) continue;
    if (position < noteStart) segments.push({ start: position, end: noteStart });
    segments.push({ start: noteStart, end: noteEnd, note });
    position = noteEnd;
  }
  if (position < end) segments.push({ start: position, end });
  return segments;
}

export function riffMusicXml({ bpm, beats, division, first, last, instrument, notes }: Score) {
  const bass = instrument === "bass";
  const name = bass ? "Bas" : "Gitara";
  const tuning = [...riffTunings[instrument]].reverse();
  const attributes = `<attributes><divisions>${division}</divisions><time><beats>${beats}</beats><beat-type>4</beat-type></time>` +
    `<staves>2</staves><clef number="1">${bass ? "<sign>F</sign><line>4</line>" : "<sign>G</sign><line>2</line><clef-octave-change>-1</clef-octave-change>"}</clef>` +
    `<clef number="2"><sign>TAB</sign><line>${bass ? 2 : 5}</line></clef><staff-details number="2">` +
    `<staff-lines>${tuning.length}</staff-lines>${tuning.map((pitch, index) =>
      `<staff-tuning line="${index + 1}">${pitchXml(pitch, "staff-tuning")}</staff-tuning>`).join("")}</staff-details></attributes>`;
  const tempo = `<direction placement="above"><direction-type><metronome><beat-unit>quarter</beat-unit>` +
    `<per-minute>${bpm}</per-minute></metronome></direction-type><staff>1</staff><sound tempo="${bpm}"/></direction>`;
  const barLength = beats * division;
  const durations = notationDurations(division);
  const measures: string[] = [];

  for (let start = first; start < last;) {
    const bar = Math.floor(start / barLength);
    const end = Math.min(last, (bar + 1) * barLength);
    const length = end - start;
    const segments = measureSegments(notes, start, end);
    const writeStaff = (staff: number) => segments.map((segment) =>
      noteXml(segment, staff, durations, division, segments.length === 1 && length === barLength)).join("");
    measures.push(`<measure number="${bar + 1}"${length < barLength ? ' implicit="yes"' : ""}>` +
      `${measures.length ? "" : attributes + tempo}${writeStaff(1)}` +
      `<backup><duration>${length}</duration></backup>${writeStaff(2)}</measure>`);
    start = end;
  }
  return '<?xml version="1.0" encoding="UTF-8"?>\n' +
    '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">\n' +
    `<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>${name}</part-name>` +
    `<score-instrument id="I1"><instrument-name>${name}</instrument-name></score-instrument>` +
    `<midi-instrument id="I1"><midi-channel>1</midi-channel><midi-program>${bass ? 34 : 25}</midi-program></midi-instrument>` +
    `</score-part></part-list><part id="P1">${measures.join("\n")}</part></score-partwise>`;
}
