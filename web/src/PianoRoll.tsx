import { memo, useEffect, useMemo, useRef, useState } from "react";
import { grid, type Score, type Note } from "./piano";
import { pitchNames } from "./harmony";

const pitches = Array.from({ length: 88 }, (_, i) => i + 21);
const dark = (p: number) => [1, 3, 6, 8, 10].includes(p % 12);
export const noteLabel = (p: number) => pitchNames[p % 12] + (Math.floor(p / 12) - 1);
export function formatTime(s: number) {
  return Math.floor(s / 60) + ":" + String(Math.floor(s % 60)).padStart(2, "0");
}

export function Keyboard({
  score,
  time,
  hand,
  index,
  onSelect,
}: {
  score: Score;
  time: number;
  hand: number;
  index: number;
  onSelect: (i: number) => void;
}) {
  const active = new Map<number, number>();
  score.notes.forEach((n, i) => {
    if ((!hand || hand === n.hand) && n.time <= time && n.time + n.duration > time) active.set(n.pitch, i);
  });
  let white = 0;
  const keys = pitches.map((p) => {
    const black = dark(p),
      i = active.get(p),
      n = i === undefined ? undefined : score.notes[i];
    const offset = black ? white - 0.33 : white++;
    return (
      <g
        key={p}
        transform={"translate(" + offset * 18 + ",0)"}
        className={n ? "hand" + n.hand : black ? "ebony" : "ivory"}
        onClick={() => {
          if (i !== undefined) onSelect(i);
        }}
      >
        <rect x={0.5} width={black ? 11 : 17} height={black ? 44 : 70} rx={2} />
        {i !== undefined && <circle cx={black ? 6 : 9} cy={black ? 35 : 53} r={i === index ? 4 : 2.5} />}
        {p % 12 === 0 && (
          <text x={9} y={65}>
            {noteLabel(p)}
          </text>
        )}
        <title>{noteLabel(p)}</title>
      </g>
    );
  });
  return (
    <div className="piano-keyboard">
      <svg role="img" aria-label="Klawiatura pianina" viewBox="0 0 936 70">
        {keys.filter((_, i) => !dark(i + 21))}
        {keys.filter((_, i) => dark(i + 21))}
      </svg>
    </div>
  );
}

type RollProps = {
  readOnly: boolean;
  score: Score;
  time: number;
  playing: boolean;
  index: number;
  hand: number;
  snap: boolean;
  select: (i: number) => void;
  setPosition: (time: number) => void;
  add: (time: number, pitch: number) => void;
  patch: (change: Partial<Note>, i: number) => void;
};
const row = 17;
const RollNotes = memo(function RollNotes({
  score,
  hand,
  index,
  scale,
}: {
  score: Score;
  hand: number;
  index: number;
  scale: number;
}) {
  return (
    <>
      {score.notes.map(
        (n, i) =>
          (!hand || n.hand === hand) && (
            <div
              key={n.id}
              data-note={i}
              title={noteLabel(n.pitch) + " · " + formatTime(n.time)}
              className={"roll-key hand" + n.hand + (index === i ? " picked" : "")}
              style={{
                left: (n.time - score.start) * scale,
                top: (108 - n.pitch) * row,
                width: Math.max(5, n.duration * scale),
              }}
            >
              {n.duration * scale > 31 ? noteLabel(n.pitch) : ""}
              <b data-stretch="true" />
            </div>
          ),
      )}
    </>
  );
});
export function PianoRoll({
  score,
  readOnly,
  time,
  playing,
  index,
  hand,
  snap,
  select,
  setPosition,
  add,
  patch,
}: RollProps) {
  const [scale, zoom] = useState(110),
    [draw, drawMode] = useState(false);
  const scroll = useRef<HTMLDivElement>(null);
  const drag = useRef<{ i: number; x: number; y: number; stretch: boolean; node: HTMLElement } | null>(null);
  const axis = useMemo(() => grid(score), [score]);
  const gutter = 42;
  function round(t: number) {
    const step = 12 / score.division;
    return snap ? axis.seconds(Math.round(axis.tick(t) / step) * step) : t;
  }
  const current = score.notes[index];
  const x = (time - score.start) * scale;
  useEffect(() => {
    const el = scroll.current;
    if (!el || !current) return;
    el.scrollTop = (108 - current.pitch) * row - el.clientHeight / 2;
    el.scrollLeft = (current.time - score.start) * scale - el.clientWidth * 0.3;
  }, [current, scale, score.start]);
  useEffect(() => {
    const el = scroll.current;
    if (playing && el && (x < el.scrollLeft || x > el.scrollLeft + el.clientWidth - gutter - 4))
      el.scrollLeft = Math.max(0, x - 45);
  }, [x, playing]);
  const lines = useMemo(() => {
    const ticks = [];
    for (let i = Math.ceil(axis.tick(score.start) / 12); i <= axis.tick(score.end) / 12; i++) {
      const at = axis.seconds(i * 12);
      ticks.push(
        <i key={i} style={{ left: (at - score.start) * scale }} className={i % score.beats === 0 ? "strong" : ""}>
          {i % score.beats === 0 ? formatTime(at) : ""}
        </i>,
      );
    }
    return ticks;
  }, [score, axis, scale]);
  return (
    <>
      <div className="piano-row">
        <button disabled={readOnly} aria-pressed={draw} onClick={() => drawMode(!draw)}>
          Rysuj nuty
        </button>
        <label>
          Powiększenie{" "}
          <input type="range" min={40} max={320} step={10} value={scale} onChange={(e) => zoom(+e.target.value)} />
        </label>
        <small>{draw ? "Dotknij siatki, aby dodać nutę." : "Przesuń nutę lub przeciągnij jej prawy brzeg."}</small>
      </div>
      <div ref={scroll} className="roll-scroll" tabIndex={0} aria-label="Edytor Piano Roll">
        <div className="roll-strip" style={{ width: (score.end - score.start) * scale + gutter, height: 88 * row }}>
          <div className="roll-labels" style={{ width: gutter }}>
            {[...pitches].reverse().map((p) => (
              <span key={p} className={dark(p) ? "dark" : ""} style={{ height: row }}>
                {noteLabel(p)}
              </span>
            ))}
          </div>
          <div
            className="roll-grid"
            style={{ left: gutter, touchAction: draw ? "none" : undefined }}
            onPointerDown={(e) => {
              const el = (e.target as HTMLElement).closest<HTMLElement>("[data-note]");
              if (!el) {
                const rect = e.currentTarget.getBoundingClientRect();
                const t = Math.max(
                  score.start,
                  Math.min(score.end, round(score.start + (e.clientX - rect.left) / scale)),
                );
                if (draw && !readOnly) add(t, 108 - Math.floor((e.clientY - rect.top) / row));
                else setPosition(t);
                return;
              }
              const i = Number(el.dataset.note);
              if (readOnly) {
                select(i);
                return;
              }
              drag.current = {
                i,
                x: e.clientX,
                y: e.clientY,
                node: el,
                stretch: !!(e.target as HTMLElement).dataset.stretch,
              };
              el.setPointerCapture(e.pointerId);
            }}
            onPointerMove={(e) => {
              const d = drag.current;
              if (!d) return;
              if (d.stretch)
                d.node.style.width = Math.max(5, score.notes[d.i].duration * scale + e.clientX - d.x) + "px";
              else
                d.node.style.transform =
                  "translate(" + (e.clientX - d.x) + "px," + Math.round((e.clientY - d.y) / row) * row + "px)";
            }}
            onPointerCancel={() => {
              const d = drag.current;
              if (d) {
                d.node.style.transform = "";
                d.node.style.width = Math.max(5, score.notes[d.i].duration * scale) + "px";
              }
              drag.current = null;
            }}
            onPointerUp={(e) => {
              const d = drag.current;
              if (!d) return;
              drag.current = null;
              const n = score.notes[d.i],
                dx = (e.clientX - d.x) / scale;
              d.node.style.transform = "";
              d.node.style.width = Math.max(5, n.duration * scale) + "px";
              select(d.i);
              if (Math.hypot(e.clientX - d.x, e.clientY - d.y) < 3) return;
              if (d.stretch) patch({ duration: round(n.time + n.duration + dx) - n.time }, d.i);
              else patch({ time: round(n.time + dx), pitch: n.pitch - Math.round((e.clientY - d.y) / row) }, d.i);
            }}
          >
            {lines}
            <RollNotes score={score} index={index} scale={scale} hand={hand} />
            <div className="roll-cursor" style={{ left: x }} />
          </div>
        </div>
      </div>
    </>
  );
}
