import { appendWindow, riffSamples, type RiffNote, type Bounds } from "./riffs";
import { detectBeat, detectTempoMap, type TempoChange } from "./beat";
export type Note = { time: number; duration: number; pitch: number; hand: number };
export type Score = Bounds & {
  notes: Note[];
  bpm: number;
  anchor: number;
  beats: number;
  division: number;
  changes: TempoChange[];
};

export async function analyze(
  audio: AudioBuffer,
  drums: AudioBuffer | undefined,
  range: Bounds,
  signal: AbortSignal,
  progress: (p: string) => void,
): Promise<Score> {
  const found: RiffNote[] = [];
  for (let start = range.start; start < range.end; start += 24) {
    const end = Math.min(start + 24, range.end);
    const bounds = { start: Math.max(range.start, start - 2), end: Math.min(range.end, end + 2) };
    progress(
      `Analiza pianina · ${1 + Math.round((start - range.start) / 24)} / ${Math.ceil((range.end - range.start) / 24)}`,
    );
    const samples = await riffSamples(audio, bounds);
    signal.throwIfAborted();
    const notes = await new Promise<RiffNote[]>((resolve, reject) => {
      const worker = new Worker(new URL("./riffs.worker.ts", import.meta.url), { type: "module" });
      const abort = () => {
        worker.terminate();
        reject(signal.reason);
      };
      signal.addEventListener("abort", abort);
      const close = () => {
        worker.terminate();
        signal.removeEventListener("abort", abort);
      };
      worker.onmessage = ({ data }) => {
        close();
        data.notes ? resolve(data.notes) : reject(Error(data.error));
      };
      worker.onerror = () => {
        close();
        reject(Error("Błąd analizy pianina."));
      };
      worker.postMessage({ samples, bounds, instrument: "piano", full: true }, [samples.buffer]);
    });
    appendWindow(found, notes, { start, end });
    if (found.length > 20000) throw Error("Ponad 20 000 nut. Wybierz krótszy fragment.");
  }
  const notes = assignHands(found);
  if (!notes.length) throw Error("Nie wykryto nut. Sprawdź odsłuch pianina.");
  const source = drums ?? audio;
  const tempo = (await detectTempoMap(source, signal)) ?? detectBeat(source) ?? detectBeat(audio);
  return {
    ...range,
    notes,
    beats: 4,
    division: 4,
    bpm: tempo?.bpm ?? 120,
    anchor: tempo?.anchor ?? 0,
    changes: tempo && "changes" in tempo ? (tempo.changes as TempoChange[]) : [],
  };
}

const values = [
  [16, "whole"],
  [12, "half"],
  [8, "half"],
  [6, "quarter"],
  [4, "quarter"],
  [3, "eighth"],
  [2, "eighth"],
  [1, "16th"],
] as const;
export function engrave(s: Score, hand: number) {
  const starts: number[] = [],
    ids = new Map<string, number>();
  let xml =
    '<?xml version="1.0" encoding="UTF-8"?><score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list><part id="P1">';
  const passages = [{ at: 0, bpm: s.bpm }, ...s.changes];
  const sorted = s.notes
    .map((n, i) => ({ ...n, i }))
    .filter((n) => !hand || n.hand === hand)
    .sort((a, b) => a.time - b.time);
  for (const [index, { at, bpm }] of passages.entries()) {
    const step = 60 / bpm / 4,
      size = s.beats * 4,
      stop = Math.min(s.end, passages[index + 1]?.at ?? s.end);
    const anchor = index ? at : s.anchor;
    const begin = Math.max(at, s.start);
    if (stop <= begin) continue;
    // Do not introduce an empty pickup measure for the silence before the first beat.
    const grid = anchor + Math.floor((begin - anchor) / (size * step)) * size * step;
    const origin =
      grid < begin &&
      grid + size * step < stop &&
      grid + size * step <=
        Math.min(
          stop,
          s.notes.reduce((v, n) => (n.time >= begin ? Math.min(v, n.time) : v), stop),
        )
        ? grid + size * step
        : grid;
    const snap = (time: number) => (Math.round((((time - origin) / step) * s.division) / 4) * 4) / s.division;
    const events = sorted
      .filter((n) => n.time < stop && n.time + n.duration > begin)
      .map((n) => {
        const a = Math.max(0, Math.min(Math.ceil((stop - origin) / step) - 1, snap(n.time)));
        return { ...n, a, b: Math.max(a + 1, snap(n.time + n.duration)) };
      });
    for (let base = 0; origin + base * step < stop - 0.000001; base += size) {
      starts.push(Math.max(begin, origin + base * step));
      xml += '<measure number="' + starts.length + '" id="bar' + starts.length + '">';
      if (starts.length === 1)
        xml +=
          "<attributes><divisions>4</divisions><time><beats>" +
          s.beats +
          '</beats><beat-type>4</beat-type></time><staves>2</staves><clef number="1"><sign>G</sign><line>2</line></clef><clef number="2"><sign>F</sign><line>4</line></clef></attributes>';
      if (!base)
        xml +=
          "<direction><direction-type><metronome><beat-unit>quarter</beat-unit><per-minute>" +
          bpm +
          '</per-minute></metronome></direction-type><sound tempo="' +
          bpm +
          '"/></direction>';
      for (const staff of [1, 2]) {
        if (staff === 2) xml += "<backup><duration>" + size + "</duration></backup>";
        const group = events.filter((n) => n.hand === staff && n.a < base + size && n.b > base);
        let t = base;
        while (t < base + size) {
          let next = base + size;
          const active = new Map<number, (typeof events)[number]>();
          for (const n of group) {
            if (n.a > t) next = Math.min(next, n.a);
            else if (n.b > t) {
              next = Math.min(next, n.b);
              active.set(n.pitch, n);
            }
          }
          const [len, type] = values.find(([l]) => l <= next - t)!;
          const chord = [...active.values()].sort((a, b) => a.pitch - b.pitch);
          for (const [j, n] of (chord.length ? chord : [null]).entries()) {
            const id = "pn" + starts.length + "s" + staff + "t" + t + "n" + j;
            xml += '<note id="' + id + '">' + (j ? "<chord/>" : "");
            const ties: string[] = [];
            if (n) {
              ids.set(id, n.i);
              const pc = n.pitch % 12;
              xml +=
                "<pitch><step>" +
                "CCDDEFFGGAAB"[pc] +
                "</step>" +
                ([1, 3, 6, 8, 10].includes(pc) ? "<alter>1</alter>" : "") +
                "<octave>" +
                (Math.floor(n.pitch / 12) - 1) +
                "</octave></pitch>";
              if (n.a < t) ties.push("stop");
              if (n.b > t + len && origin + (t + len) * step < stop) ties.push("start");
            } else xml += "<rest/>";
            xml +=
              "<duration>" +
              len +
              "</duration>" +
              ties.map((x) => '<tie type="' + x + '"/>').join("") +
              "<voice>" +
              staff +
              "</voice><type>" +
              type +
              "</type>" +
              ([3, 6, 12].includes(len) ? "<dot/>" : "") +
              "<staff>" +
              staff +
              "</staff>";
            if (ties.length)
              xml += "<notations>" + ties.map((x) => '<tied type="' + x + '"/>').join("") + "</notations>";
            xml += "</note>";
          }
          t += len;
        }
      }
      xml += "</measure>";
    }
  }
  return { xml: xml + "</part></score-partwise>", starts, ids };
}

export function assignHands(found: Pick<Note, "duration" | "pitch" | "time">[]) {
  const notes: Note[] = [];
  let left = 48,
    right = 67;
  for (const { pitch, time, duration } of found) {
    if (duration < 0.07 || pitch < 21 || pitch > 108) continue;
    const cost = (hand: number, last: number) => {
      let span = 0;
      for (let i = notes.length - 1; i >= 0 && time - notes[i].time < 0.09; i--)
        if (notes[i].hand === hand) span = Math.max(span, Math.abs(notes[i].pitch - pitch));
      return Math.abs(pitch - last) + Math.max(0, span - 12) * 4 + Math.abs(pitch - (hand === 1 ? 68 : 48)) * 0.85;
    };
    const hand = pitch <= 52 ? 2 : pitch >= 67 ? 1 : cost(1, right) <= cost(2, left) ? 1 : 2;
    if (hand === 1) right = pitch;
    else left = pitch;
    notes.push({ pitch, time, duration, hand });
  }
  return notes;
}
