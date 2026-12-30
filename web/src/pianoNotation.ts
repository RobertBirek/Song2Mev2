import { grid, quantize, type Score } from "./piano";
import { pitchNames } from "./harmony";

const fifths = [0, -5, 2, -3, 4, -1, 6, 1, -4, 3, -2, 5];
function signature(key: string) {
  const root = pitchNames.indexOf(key.replace(/m$/, ""));
  return root < 0 ? 0 : fifths[(root + (key.endsWith("m") ? 3 : 0)) % 12];
}
function spell(pitch: number, flat: boolean, root = false) {
  const pc = pitch % 12,
    alter = [1, 3, 6, 8, 10].includes(pc) ? (flat ? -1 : 1) : 0;
  const name = (flat ? "CDDEEFGGAABB" : "CCDDEFFGGAAB")[pc];
  const prefix = root ? "root-" : "";
  return (
    "<" +
    prefix +
    "step>" +
    name +
    "</" +
    prefix +
    "step>" +
    (alter ? "<" + prefix + "alter>" + alter + "</" + prefix + "alter>" : "")
  );
}
function symbol(notes: number[], flat: boolean) {
  const pcs = new Set(notes.map((p) => p % 12));
  for (const root of pcs)
    for (const third of [4, 3]) {
      if (pcs.has((root + third) % 12) && pcs.has((root + 7) % 12))
        return (
          "<harmony><root>" +
          spell(root, flat, true) +
          "</root><kind>" +
          (third === 4 ? "major" : "minor") +
          "</kind></harmony>"
        );
    }
  return "";
}

const values: [number, string, boolean?, boolean?][] = [
  [48, "whole"],
  [36, "half", true],
  [24, "half"],
  [18, "quarter", true],
  [12, "quarter"],
  [9, "eighth", true],
  [8, "quarter", false, true],
  [6, "eighth"],
  [4, "eighth", false, true],
  [3, "16th"],
  [2, "16th", false, true],
  [1, "32nd", false, true],
];
type Event = ReturnType<typeof quantize>[number];

function laneXml(
  events: Event[],
  start: number,
  stop: number,
  staff: number,
  voice: number,
  flat: boolean,
  ids: Map<string, number>,
  bar: number,
  pedalAt: (at: number) => string,
  mark?: (id: string, a: number, b: number) => void,
) {
  const chunks: { at: number; value: (typeof values)[number]; active: Event[] }[] = [];
  for (let at = start; at < stop; ) {
    const active = events.filter((e) => e.a <= at && at < e.b);
    const next = Math.min(stop, ...events.map((e) => (e.a > at ? e.a : e.b > at ? e.b : stop)));
    let room = next - at;
    const phase = ((at % 12) + 12) % 12;
    if (phase && room > 12 - phase) room = 12 - phase;
    const value = values.find(([len]) => len <= room)!;
    chunks.push({ at, value, active });
    at += value[0];
  }
  let xml = "";
  for (const [
    k,
    {
      at,
      value: [len, type, dot, triplet],
      active,
    },
  ] of chunks.entries()) {
    const near = (offset: number, level: number) => {
      const other = chunks[k + offset];
      return (
        other &&
        Math.floor(other.at / 12) === Math.floor(at / 12) &&
        other.active.length &&
        other.value[0] <= level
      );
    };
    if (voice === 1 && staff === 2) xml += pedalAt(at);
    if (!active.length && voice > 1) {
      xml +=
        "<forward><duration>" +
        len +
        "</duration><voice>" +
        ((staff - 1) * 100 + voice) +
        "</voice><staff>" +
        staff +
        "</staff></forward>";
      continue;
    }
    for (const [j, event] of (active.length ? active : [null]).entries()) {
      const id = "pn" + bar + "s" + staff + "v" + voice + "t" + k + "n" + j;
      const dynamics =
        event && event.a === at ? ' dynamics="' + Math.round((event.n.velocity * 100) / 90) + '"' : "";
      xml += '<note id="' + id + '"' + dynamics + ">" + (j ? "<chord/>" : "");
      const ties: string[] = [];
      if (event) {
        ids.set(id, event.i);
        mark?.(id, at, at + len);
        const pitch = event.n.pitch;
        xml +=
          "<pitch>" + spell(pitch, flat) + "<octave>" + (Math.floor(pitch / 12) - 1) + "</octave></pitch>";
        if (event.a < at) ties.push("stop");
        if (event.b > at + len) ties.push("start");
      } else xml += "<rest/>";
      xml +=
        "<duration>" +
        len +
        "</duration>" +
        ties.map((x) => '<tie type="' + x + '"/>').join("") +
        "<voice>" +
        ((staff - 1) * 100 + voice) +
        "</voice><type>" +
        type +
        "</type>" +
        (dot ? "<dot/>" : "") +
        (triplet
          ? "<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>"
          : "") +
        "<staff>" +
        staff +
        "</staff>";
      if (event && !j)
        for (const [i, level] of [6, 3, 1].entries()) {
          const prev = near(-1, level),
            next = near(1, level);
          if (len <= level && (prev || next))
            xml +=
              '<beam number="' + (i + 1) + '">' + (prev ? (next ? "continue" : "end") : "begin") + "</beam>";
        }
      let notation = ties.map((x) => '<tied type="' + x + '"/>').join("");
      if (triplet && !j) {
        const same = (o: number) =>
          chunks[k + o]?.value[3] && Math.floor(chunks[k + o].at / 12) === Math.floor(at / 12);
        if (!same(-1)) notation += '<tuplet type="start"/>';
        if (!same(1)) notation += '<tuplet type="stop"/>';
      }
      if (notation) xml += "<notations>" + notation + "</notations>";
      xml += "</note>";
    }
  }
  return xml;
}

export type PracticeLayout = { first: number; count: number; marks: [string, number, number][] };

export function engrave(s: Score, hand: number, practice?: PracticeLayout) {
  const events = quantize(s, s.notes, s.written).filter((e) => !hand || e.n.hand === hand);
  const { tick, seconds } = grid(s),
    size = 12 * s.beats,
    keys = signature(s.key);
  const starts: number[] = [],
    ids = new Map<string, number>();
  const flat = keys < 0;
  // Verovio places pedal lines at the current cursor even if a MusicXML
  // direction carries an offset. Anchor visible changes to the bass voice.
  // MIDI and sound directions retain the sub-beat timing.
  let down = false;
  function pedalAt(at: number) {
    const pressed = s.pedals.some((p) => tick(p.time) <= at && tick(p.end) > at);
    if (pressed === down) return "";
    down = pressed;
    return (
      '<direction placement="below"><direction-type><pedal type="' +
      (down ? "start" : "stop") +
      '" line="yes"/></direction-type><staff>2</staff></direction>'
    );
  }
  let xml =
    '<?xml version="1.0" encoding="UTF-8"?><score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list><part id="P1">';
  // Assign non-overlapping voices after quantization. Notes with one common
  // attack stay in the same chord until individual keys are released.
  const lanes: Event[][][] = [[], [], []];
  const ends = new Map<Event[], number>();
  for (const e of events.sort((a, b) => a.a - b.a || b.b - a.b)) {
    const group = lanes[e.n.hand];
    let lane = group.find((l) => l.at(-1)?.a === e.a);
    if (!lane) lane = group.find((l) => (ends.get(l) ?? -Infinity) <= e.a);
    if (!lane) {
      lane = [];
      group.push(lane);
    }
    lane.push(e);
    ends.set(lane, Math.max(e.b, ends.get(lane) ?? -Infinity));
  }
  function mark(id: string, a: number, b: number) {
    practice?.marks.push([id, seconds(a), seconds(b)]);
  }
  const first = Math.ceil(tick(s.start) - 1e-6);
  const last = Math.max(first + 1, ...events.map((n) => n.b));
  let from = first;
  const downbeat = Math.ceil(first / size) * size;
  if (!practice && downbeat > first && events.length && events[0].a >= downbeat) from = downbeat;
  const tempo = [{ at: s.start, bpm: s.bpm }, ...s.changes].filter((c) => c.at < s.end);
  while (practice ? starts.length < practice.count : from < last) {
    const stop = (Math.floor(from / size) + 1) * size;
    const partial = stop - from !== size,
      bar = starts.length + (practice?.first ?? 1);
    starts.push(Math.max(s.start, seconds(from)));
    xml += '<measure number="' + bar + '" id="bar' + bar + '"' + (partial ? ' implicit="yes"' : "") + ">";
    if (starts.length === 1)
      xml +=
        "<attributes><divisions>12</divisions><key><fifths>" +
        keys +
        "</fifths><mode>" +
        (s.key.endsWith("m") ? "minor" : "major") +
        "</mode></key><time><beats>" +
        s.beats +
        '</beats><beat-type>4</beat-type></time><staves>2</staves><clef number="1"><sign>G</sign><line>2</line></clef><clef number="2"><sign>F</sign><line>4</line></clef></attributes>';
    const markings = tempo.filter(
      (c) => Math.round(tick(c.at)) < stop && (starts.length === 1 || Math.round(tick(c.at)) >= from),
    );
    for (const c of markings.filter(
      (c, i) =>
        Math.round(tick(c.at)) > from || !markings[i + 1] || Math.round(tick(markings[i + 1].at)) > from,
    )) {
      xml +=
        "<direction><direction-type><metronome><beat-unit>quarter</beat-unit><per-minute>" +
        c.bpm +
        "</per-minute></metronome></direction-type><offset>" +
        Math.max(0, Math.round(tick(c.at)) - from) +
        '</offset><sound tempo="' +
        c.bpm +
        '"/></direction>';
    }
    for (const p of s.pedals) {
      for (const [at, type] of [
        [p.time, "start"],
        [p.end, "stop"],
      ] as const) {
        const offset = Math.round(tick(at)) - from;
        if (offset >= 0 && offset < stop - from)
          xml +=
            '<sound damper-pedal="' +
            (type === "start" ? "yes" : "no") +
            '"><offset>' +
            offset +
            "</offset></sound>";
      }
    }
    if (s.chords)
      xml += symbol(
        events.filter((e) => e.a >= from && e.a < from + 12).map((e) => e.n.pitch),
        flat,
      );
    let emitted = false;
    for (const staff of [1, 2]) {
      for (let v = 0; v < Math.max(1, lanes[staff].length); v++) {
        const group = (lanes[staff][v] ?? []).filter((n) => n.a < stop && n.b > from);
        if (v && !group.length) continue;
        if (emitted) xml += "<backup><duration>" + (stop - from) + "</duration></backup>";
        xml += laneXml(group, from, stop, staff, v + 1, flat, ids, bar, pedalAt, practice ? mark : undefined);
        emitted = true;
      }
    }
    if (down && (practice ? starts.length === practice.count : stop >= last))
      xml +=
        '<direction placement="below"><direction-type><pedal type="stop" line="yes"/></direction-type><staff>2</staff></direction>';
    if (practice && starts.length === practice.count)
      xml += '<barline location="right"><bar-style>light-heavy</bar-style></barline>';
    xml += "</measure>";
    from = stop;
  }
  return { xml: xml + "</part></score-partwise>", starts, ids, end: seconds(from) };
}

export async function pianoMidi(s: Score, hand: number) {
  const { Midi } = await import("@tonejs/midi");
  const file = new Midi(),
    { tick } = grid(s);
  const ticks = (time: number) =>
    Math.max(0, Math.round(((tick(time) - tick(s.start)) * file.header.ppq) / 12));
  const current = s.changes.filter((c) => c.at <= s.start).at(-1)?.bpm ?? s.bpm;
  file.header.tempos = [
    { ticks: 0, bpm: current },
    ...s.changes
      .filter((c) => c.at > s.start && c.at < s.end)
      .map((c) => ({ ticks: ticks(c.at), bpm: c.bpm })),
  ];
  file.header.timeSignatures = [{ ticks: 0, timeSignature: [s.beats, 4] }];
  file.header.update();
  for (const h of [1, 2]) {
    if (hand && hand !== h) continue;
    const track = file.addTrack();
    // Separate channels prevent a release in one hand from silencing a
    // same-tick reattack in the other when players merge the tracks.
    track.channel = h - 1;
    track.name = h === 1 ? "Prawa" : "Lewa";
    for (const n of s.notes)
      if (n.hand === h) {
        track.addNote({
          ticks: ticks(n.time),
          durationTicks: Math.max(1, ticks(n.time + n.duration) - ticks(n.time)),
          midi: n.pitch,
          velocity: n.velocity / 127,
        });
      }
    for (const p of s.pedals) {
      track.addCC({ number: 64, ticks: ticks(p.time), value: 1 });
      track.addCC({ number: 64, ticks: ticks(p.end), value: 0 });
    }
  }
  return new Blob([new Uint8Array(file.toArray())], { type: "audio/midi" });
}
