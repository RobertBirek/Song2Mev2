import { useState } from "react";
import { ListMinus } from "lucide-react";
import { IconButton } from "./IconButton";
import { flushSync } from "react-dom";
import { intersection, laneClip, type Lane, type Session } from "./multitrack";
import type { Settings } from "./takes";

type Props = {
  session: Session; settings: Settings; busy: boolean; playing: boolean; hasGuitar: boolean; differs: boolean;
  update: (next: Session) => void; solo?: string; preview: (lane?: Lane) => void; stop: () => void; exportMix: () => void; record: () => void;
};
const seconds = (s: number) => Math.round(s * 1000) / 1000;
const clock = new Intl.NumberFormat("pl-PL", { minimumIntegerDigits: 2 });
const time = (s: number) => `${Math.floor(seconds(s) / 60)}:${clock.format(seconds(s) % 60)}`;

type Draft = { start: string; end: string };
function readTrim(lane: Lane, draft?: Draft) {
  if (!draft) return laneClip(lane);
  const start = parseFloat(draft.start), end = parseFloat(draft.end);
  if (start !== seconds(start) || end !== seconds(end) || start >= end) return null;
  // Keep sample-accurate recording edges even when displaying milliseconds.
  const trim = { start: start === seconds(lane.start) ? lane.start : start,
    end: end === seconds(lane.end) ? lane.end : end };
  return laneClip(lane, trim);
}

export function MultitrackPanel({ session, settings, busy, playing, hasGuitar, differs, update, solo, preview, stop, exportMix, record }: Props) {
  const { lanes, includeBacking, matchLevel } = session;
  const { start, end, part, tempo, semitones } = settings;
  const [drafts, setDrafts] = useState(() => new Map<string, Draft>());
  const clips = lanes.map(l => readTrim(l, drafts.get(l.key[1])));
  const windows = clips.map(clip => intersection(clip, settings));
  const active = lanes.some((l, i) => windows[i] && !l.mute && l.gain > 0);
  const invalidEdit = lanes.some((l, i) => !clips[i] && drafts.has(l.key[1]));
  const disabled = busy || !active || invalidEdit;
  function bar(span: { start: number; end: number }) {
    return { left: `${100 * Math.max(0, Math.min(1, (span.start - start) / (end - start)))}%`,
      width: `${100 * Math.max(0, Math.min(end, span.end) - Math.max(start, span.start)) / (end - start)}%` };
  }
  return <section className="multitrack" aria-label="Studio wielościeżkowe">
    <h3>Studio wielościeżkowe · {lanes.length}/4</h3>
    <p>{time(start)} – {time(end)} · {Math.round(tempo * 100)}% tempa · {semitones} półtonów.
      {" "}Zakres, tempo i tonacja są zapamiętywane z miksem.</p>
    {differs && <div className="take-row"><button disabled={busy} onClick={() => update({ ...session, timeline: undefined })}>
      Użyj bieżącego zakresu, tempa i tonacji miksera</button></div>}
    <div className="take-row">
      <label><input disabled={busy} type="checkbox" checked={includeBacking}
        onChange={e => update({ ...session, includeBacking: e.target.checked })} />Dodaj podkład</label>
      <label><input disabled={busy} type="checkbox" checked={!!matchLevel}
        onChange={e => update({ ...session, matchLevel: e.target.checked })} />Wyrównaj głośność podejść</label>
    </div>
    {includeBacking && <p>Aktywne nagrania zastępują odpowiednie partie oryginału w całym wybranym zakresie.
      {!hasGuitar && " Gitara nie jest wydzielona, więc pozostanie w podkładzie."}</p>}
    {matchLevel && <p>Wyłącz wyrównanie, by wrócić do ręcznych poziomów. Poziom 0% nadal wycisza partię.
      {" "}Dla nagrania po cięciu cel to −18 dBFS RMS, szczyt do −1 dBFS, wzmocnienie do +18 dB.</p>}
    <div className="take-row">
      {lanes.map((lane, i) => <button key={lane.key[1]} aria-pressed={solo === lane.key[1]}
        disabled={(busy && !playing) || !windows[i] || !lane.gain}
        onClick={() => solo === lane.key[1] ? stop() : preview(lane)}>Solo: {lane.key[2]}</button>)}
    </div>
    <small>Solo działa też na wyciszonej ścieżce. Kliknij ponownie, żeby zatrzymać.</small>
    <p>Wpisz czas w sekundach utworu. Enter lub wyjście z pola zapisuje cięcie w miksie. Zachowasz całe nagranie.</p>
    {lanes.map((lane, i) => {
      const [, id, name] = lane.key;
      const saved = laneClip(lane);
      const blocked = !saved;
      const clip = clips[i] ?? saved ?? lane;
      const invalid = !blocked && !clips[i];
      const resetLabel = blocked ? "Przywróć całe nagranie" : "Cofnij cięcie";
      const draft = drafts.get(id);
      const edit = (patch: Partial<Lane>) => update({ ...session, lanes: lanes.map(l => l === lane ? { ...l, ...patch } : l) });
      function clearDraft() {
        if (!draft) return;
        const next = new Map(drafts);
        next.delete(id);
        setDrafts(next);
      }
      function boundary(label: string, field: "start" | "end") {
        return <label>{label} (s)
          <input type="number" step="0.001" disabled={blocked} min={seconds(lane.start)} max={seconds(lane.end)}
            aria-label={`${label} (s): ${name}`} aria-invalid={invalid} value={draft?.[field] ?? seconds(clip[field])}
            onChange={e => {
              const values = draft ?? { start: String(seconds(clip.start)), end: String(seconds(clip.end)) };
              setDrafts(new Map(drafts).set(id, { ...values, [field]: e.target.value }));
            }}
            onKeyDown={e => {
              if (e.key === "Enter") e.currentTarget.blur();
              if (e.key === "Escape" && draft) { e.preventDefault(); clearDraft(); }
            }}
            onBlur={() => {
              if (!draft || invalid) return;
              // A slider can fire input in the same task as focusout. It must see the committed cut.
              flushSync(() => {
                clearDraft();
                edit({ trim: clip.start === lane.start && clip.end === lane.end ? undefined : clip });
              });
            }} />
        </label>;
      }
      function slider(label: string, field: "gain" | "pan" | "tone" | "reverb", min: number, max: number) {
        const value = lane[field];
        const auto = field === "gain" && matchLevel;
        const text = auto && value ? "Auto" : field === "tone" ? `${value} dB` : field === "pan"
          ? value ? `${value < 0 ? "L" : "P"} ${Math.round(Math.abs(value) * 100)}` : "Środek"
          : `${Math.round(value * 100)}%`;
        return <label>{label} <small>{text}</small>
          <input type="range" min={min} max={max} step={field === "tone" ? 1 : 0.01} value={value} disabled={auto}
            aria-label={`${label}: ${name}`} aria-valuetext={text} onChange={e => edit({ [field]: e.target.valueAsNumber })} />
        </label>;
      }
      return <fieldset key={id} disabled={busy}>
        <legend>{i+1} · {lane.part === "vocals" ? "Wokal" : "Gitara"} · {name}</legend>
        <div className="lane-time" aria-hidden="true">
          <i style={bar(lane)} />{!blocked && <i style={bar(clip)} />}
        </div>
        {blocked && <p role="alert">Zapisane cięcie jest nieprawidłowe. Aby włączyć tę ścieżkę, przywróć całe nagranie.</p>}
        <div className="lane-cut">
          {boundary("Początek", "start")}{boundary("Koniec", "end")}
          <button aria-label={`${resetLabel}: ${name}`} disabled={!blocked && !lane.trim && !draft}
            onClick={() => { clearDraft(); edit({ trim: undefined }); }}>{resetLabel}</button>
        </div>
        {invalid && <p role="alert">Wpisz początek przed końcem w zakresie {seconds(lane.start)}–{seconds(lane.end)} s
          {" "}(do 3 miejsc po przecinku). Esc przywraca ostatnie cięcie.</p>}
        <div className="take-row">
          <small>{time(clip.start)} – {time(clip.end)}{clips[i] && !windows[i] ? " · poza zakresem" : ""}</small>
          <label><input type="checkbox" aria-label={`Wycisz: ${name}`} disabled={blocked} checked={blocked || lane.mute}
            onChange={e => edit({ mute: e.target.checked })} />Wycisz</label>
          <IconButton icon={ListMinus} label={`Usuń z miksu: ${name}`} onClick={() => {
            clearDraft();
            update({ ...session, lanes: lanes.filter(l => l !== lane) });
          }}>Usuń z miksu</IconButton>
        </div>
        <div className="lane-controls">{slider("Głośność", "gain", 0, 2)}{slider("Panorama", "pan", -1, 1)}</div>
        <details><summary>Efekty: {name}</summary>
          <div className="lane-controls">{slider("Barwa", "tone", -12, 12)}{slider("Pogłos", "reverb", 0, 1)}</div>
          <label><input type="checkbox" checked={lane.compress} aria-label={`Kompresor: ${name}`}
            onChange={e => edit({ compress: e.target.checked })} />Kompresor</label>
        </details>
      </fieldset>;
    })}
    {!active && !invalidEdit && <p>Włącz co najmniej jedną ścieżkę w wybranym zakresie.</p>}
    <div className="take-row">
      {playing ? <button onClick={stop}>Zatrzymaj miks</button> :
        <button className="primary" disabled={disabled} onClick={() => preview()}>Odsłuchaj miks</button>}
      <button disabled={disabled} onClick={exportMix}>Pobierz wykonanie WAV</button>
      <button className="take-record" disabled={disabled} onClick={record}>Dograj do miksu</button>
    </div>
    <small>Dogrywasz: {part === "vocals" ? "wokal" : "gitara"}. Załóż słuchawki. Zapisz nowe podejście i dodaj je do miksu.</small>
  </section>;
}
