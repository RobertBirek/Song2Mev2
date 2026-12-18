import type { Lane, Session } from "./multitrack";
import type { Settings } from "./takes";

type Props = {
  session: Session; settings: Settings; busy: boolean; playing: boolean; hasGuitar: boolean; differs: boolean;
  update: (next: Session) => void; preview: () => void; stop: () => void; exportMix: () => void; record: () => void;
};
const time = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

export function MultitrackPanel({ session, settings, busy, playing, hasGuitar, differs, update, preview, stop, exportMix, record }: Props) {
  const { lanes, includeBacking } = session;
  const { start, end, part, tempo, semitones } = settings;
  const active = lanes.some(l => !l.mute && l.gain > 0 && l.start < end && l.end > start);
  return <section className="multitrack" aria-label="Studio wielościeżkowe">
    <h3>Studio wielościeżkowe · {lanes.length}/4</h3>
    <p>{time(start)} – {time(end)} · {Math.round(tempo * 100)}% tempa · {semitones} półtonów.
      {" "}Zakres, tempo i tonacja są zapamiętywane z miksem.</p>
    {differs && <div className="take-row"><button disabled={busy} onClick={() => update({ ...session, timeline: undefined })}>
      Użyj bieżącego zakresu, tempa i tonacji miksera</button></div>}
    <label><input disabled={busy} type="checkbox" checked={includeBacking}
      onChange={e => update({ ...session, includeBacking: e.target.checked })} />Dodaj podkład</label>
    {includeBacking && <p>Aktywne nagrania zastępują odpowiednie partie oryginału w całym wybranym zakresie.
      {!hasGuitar && " Gitara nie jest wydzielona, więc pozostanie w podkładzie."}</p>}
    {lanes.map((lane, i) => {
      const name = lane.key[2];
      const edit = (patch: Partial<Lane>) => update({ ...session, lanes: lanes.map(l => l === lane ? { ...l, ...patch } : l) });
      function slider(label: string, field: "gain" | "pan" | "tone" | "reverb", min: number, max: number) {
        const value = lane[field];
        const text = field === "tone" ? `${value} dB` : field === "pan"
          ? value ? `${value < 0 ? "L" : "P"} ${Math.round(Math.abs(value) * 100)}` : "Środek"
          : `${Math.round(value * 100)}%`;
        return <label>{label} <small>{text}</small>
          <input type="range" min={min} max={max} step={field === "tone" ? 1 : 0.01} value={value}
            aria-label={`${label}: ${name}`} aria-valuetext={text} onChange={e => edit({ [field]: e.target.valueAsNumber })} />
        </label>;
      }
      return <fieldset key={lane.key[1]} disabled={busy}>
        <legend>{i+1} · {lane.part === "vocals" ? "Wokal" : "Gitara"} · {name}</legend>
        <div className="lane-time">
          <i style={{ left: `${100 * Math.max(0, Math.min(1, (lane.start - start) / (end - start)))}%`,
            width: `${100 * Math.max(0, Math.min(end, lane.end) - Math.max(start, lane.start)) / (end - start)}%` }} />
        </div>
        <div className="take-row">
          <small>{time(lane.start)} – {time(lane.end)}{lane.end <= start || lane.start >= end ? " · poza zakresem" : ""}</small>
          <label><input type="checkbox" aria-label={`Wycisz: ${name}`} checked={lane.mute}
            onChange={e => edit({ mute: e.target.checked })} />Wycisz</label>
          <button aria-label={`Usuń z miksu: ${name}`} onClick={() => update({ ...session, lanes: lanes.filter(l => l !== lane) })}>Usuń z miksu</button>
        </div>
        <div className="lane-controls">{slider("Głośność", "gain", 0, 2)}{slider("Panorama", "pan", -1, 1)}</div>
        <details><summary>Efekty: {name}</summary>
          <div className="lane-controls">{slider("Barwa", "tone", -12, 12)}{slider("Pogłos", "reverb", 0, 1)}</div>
          <label><input type="checkbox" checked={lane.compress} aria-label={`Kompresor: ${name}`}
            onChange={e => edit({ compress: e.target.checked })} />Kompresor</label>
        </details>
      </fieldset>;
    })}
    {!active && <p>Włącz co najmniej jedną ścieżkę w wybranym zakresie.</p>}
    <div className="take-row">
      {playing ? <button onClick={stop}>Zatrzymaj miks</button> :
        <button className="primary" disabled={!active || busy} onClick={preview}>Odsłuchaj miks</button>}
      <button disabled={!active || busy} onClick={exportMix}>Pobierz wykonanie WAV</button>
      <button className="take-record" disabled={!active || busy} onClick={record}>Dograj do miksu</button>
    </div>
    <small>Dogrywasz: {part === "vocals" ? "wokal" : "gitara"}. Załóż słuchawki. Zapisz nowe podejście i dodaj je do miksu.</small>
  </section>;
}
