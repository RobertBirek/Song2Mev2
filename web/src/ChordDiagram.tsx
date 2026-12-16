import { memo } from "react";
import { chordParts, guitarShape, intervals, pitchNames } from "./harmony";

import { easyShape } from "./guitar";

function Guitar({ chord, easy }: { chord: string; easy: boolean }) {
  const shape = easy ? easyShape(chord) : guitarShape(chord);
  const first = Math.max(1, Math.max(...shape.map(f => f ?? 0)) - 3);
  return <svg viewBox="0 0 106 88" role="img" aria-label={`Gitara: ${chord}`}>
    <title>{shape.map(f => f ?? "×").join(" · ")}</title>
    {first > 1 && <text x="1" y="31">{first}.</text>}
    {[0, 1, 2, 3, 4].map(f => <path key={f} d={`M18 ${18 + f * 16}h75`} stroke="currentColor"
      strokeWidth={!f && first === 1 ? 3 : 1} />)}
    {shape.map((f, i) => <g key={i} transform={`translate(${18 + 15 * i},0)`}>
      <path d="M0 18V82" stroke="currentColor" />
      {f ? <circle cy={26 + (f - first) * 16} r="5.6" fill="var(--teal)" />
        : <text textAnchor="middle" y="12">{f === 0 ? "○" : "×"}</text>}
    </g>)}
  </svg>;
}

function Piano({ chord }: { chord: string }) {
  const { pitch, quality } = chordParts(chord);
  const notes = intervals[quality].map(n => (pitch + n) % 12);
  return <svg viewBox="0 0 140 86" role="img" aria-label={`Pianino: ${chord}`}>
    <title>{notes.map(n => pitchNames[n]).join(" · ")}</title>
    {[0, 2, 4, 5, 7, 9, 11].map((n, i) => <rect key={n} x={20 * i} width="19" height="80" rx="2"
      fill={notes.includes(n) ? "var(--teal)" : "#f5fafb"} />)}
    {[1, 3, 6, 8, 10].map((n, i) => <rect key={n} x={[13, 33, 73, 93, 113][i]} width="13" height="50"
      stroke="#121927" rx="2" fill={notes.includes(n) ? "var(--teal)" : "#121927"} />)}
  </svg>;
}

export const ChordDiagram = memo(function ChordDiagram({ chord, sound, guitar, next, easy }: {
  chord: string; sound: string; guitar: boolean; next: boolean; easy: boolean;
}) {
  return <div className="sheet-diagram">
    <div><small>{next ? "Następny" : "Teraz"}</small><strong>{chord || "—"}</strong>
      {sound && sound !== chord && <small>Brzmi: {sound}</small>}</div>
    {chord && (guitar ? <Guitar chord={chord} easy={easy} /> : <Piano chord={chord} />)}
  </div>;
});
