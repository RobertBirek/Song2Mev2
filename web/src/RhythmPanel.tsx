import { memo, useEffect, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import { IconButton } from "./IconButton";
import type { Player } from "./audio";
import { beatTimes, detectBeat, detectTempoMap, tempoAt, type Rhythm, type TempoChange } from "./beat";

type Props = { player: Player; time: number; rhythm: Rhythm; onChange: (value: Rhythm) => void };

export function RhythmPanel({ player, time, rhythm, onChange }: Props) {
  const [message, setMessage] = useState("");
  const [bpm, setBpm] = useState(String(rhythm.bpm));
  const [anchor, setAnchor] = useState(String(rhythm.anchor));
  const [pending, setPending] = useState(false);
  const task = useRef<AbortController | null>(null);
  const changes = rhythm.changes ?? [];
  const { drums, a_drums, instrumental, bass } = player.buffers;
  const source = drums ?? a_drums ?? instrumental ?? bass;
  const rates = [rhythm.bpm, ...changes.map(c => c.bpm)];

  useEffect(() => setBpm(String(rhythm.bpm)), [rhythm.bpm]);
  useEffect(() => setAnchor(String(rhythm.anchor)), [rhythm.anchor]);
  useEffect(() => {
    setPending(false);
    return () => task.current?.abort();
  }, [rhythm, player]);

  function scaleTempo(factor: number) {
    const scale = (value: number) => Math.round(value * factor * 10) / 10;
    setMessage("");
    onChange({ ...rhythm, bpm: scale(rhythm.bpm), changes: changes.map(c => ({ ...c, bpm: scale(c.bpm) })) });
  }

  async function detect(variable: boolean) {
    if (!source || pending) return;
    const controller = task.current = new AbortController();
    setPending(true);
    setMessage("");
    try {
      const result = variable ? await detectTempoMap(source, controller.signal) : detectBeat(source);
      if (controller.signal.aborted) return;
      if (!result) {
        setMessage(variable ? "Brak wyraźnych zmian tempa. Zachowano obecną siatkę."
          : "Brak wyraźnego pulsu. Wpisz BPM i ustaw początek taktu ręcznie.");
        return;
      }
      onChange({ ...rhythm, changes: [], ...result, grid: true });
      setMessage(variable ? "Sprawdź położenie zmian na siatce. Możesz je poprawić lub cofnąć."
        : `Szacowane tempo: ${result.bpm} BPM. Sprawdź akcent pierwszej miary.`);
    } catch {
      if (!controller.signal.aborted) setMessage("Analiza rytmu nie powiodła się.");
    } finally {
      if (!controller.signal.aborted) setPending(false);
    }
  }

  function edit(index: number, change?: TempoChange) {
    const next = changes.filter((_, i) => i !== index);
    if (change) {
      if (change.at <= 0 || change.at >= player.duration || next.some(c => Math.abs(c.at - change.at) < .1 - 1e-8)) {
        setMessage("Wybierz miejsce wewnątrz utworu, co najmniej 0,1 s od innej zmiany.");
        return false;
      }
      next.push(change);
      next.sort((a, b) => a.at - b.at);
    }
    setMessage("");
    onChange({ ...rhythm, changes: next, grid: true });
    return true;
  }

  return <details className="rhythm-panel">
    <summary>Rytm i metronom</summary>
    <div className="practice-tempo">
      <button type="button" disabled={pending} onClick={() => detect(false)}>Wykryj BPM</button>
      <button type="button" disabled={pending} onClick={() => detect(true)}>Wykryj zmiany tempa</button>
      <label>BPM utworu <input type="number" min="30" max="300" step="0.1" value={bpm}
        onChange={({ target }) => {
          setBpm(target.value);
          setMessage("");
          if (target.validity.valid && target.value) onChange({ ...rhythm, bpm: target.valueAsNumber });
        }} onBlur={() => setBpm(String(rhythm.bpm))} /></label>
      <IconButton disabled={Math.min(...rates) < 60} onClick={() => scaleTempo(.5)}
        label="½ BPM · Podziel BPM przez dwa" hint="Podziel BPM przez dwa">½ BPM</IconButton>
      <IconButton disabled={Math.max(...rates) > 150} onClick={() => scaleTempo(2)}
        label="2× BPM · Podwój BPM" hint="Podwój BPM">2× BPM</IconButton>
      <label>Metrum utworu <select value={rhythm.beats} onChange={(e) => onChange({ ...rhythm, beats: Number(e.target.value) })}>
        {[2, 3, 4].map((n) => <option key={n} value={n}>{n}/4</option>)}
      </select></label>
      <label>Początek taktu (s) <input type="number" min="0" max={player.duration} step="0.001" value={anchor}
        onChange={({ target }) => {
          setAnchor(target.value);
          if (target.validity.valid && target.value) onChange({ ...rhythm, anchor: target.valueAsNumber });
        }} onBlur={() => setAnchor(String(rhythm.anchor))} /></label>
      <button type="button" onClick={() => {
        const anchor = Math.floor(player.time * 1000) / 1000;
        setAnchor(String(anchor));
        onChange({ ...rhythm, anchor, grid: true });
      }}>Tu zaczyna się takt</button>
      <label><input type="checkbox" checked={rhythm.grid} onChange={(e) => onChange({ ...rhythm, grid: e.target.checked })} /> Siatka taktów</label>
      <label><input type="checkbox" checked={rhythm.snap} onChange={(e) => onChange({ ...rhythm, snap: e.target.checked })} /> Przyciągaj A–B do taktów</label>
      <label><input type="checkbox" checked={rhythm.click} onChange={(e) => onChange({ ...rhythm, click: e.target.checked })} /> Metronom</label>
      <small>Odsłuch: {Number((tempoAt(rhythm, time) * player.tempo).toFixed(1))} BPM · klik tylko w odsłuchu</small>
    </div>
    <div className="tempo-map">
      <button type="button" disabled={pending || changes.length >= 64} onClick={() => {
        const at = Math.round(player.time * 1000) / 1000;
        edit(-1, { at, bpm: tempoAt(rhythm, at) });
      }}>Dodaj zmianę w miejscu odtwarzania</button>
      <small>Każda zmiana zaczyna nowy takt. „Wykryj BPM” przywraca stałe tempo. Ustawienia zachowasz przez „Zapisz miks”.</small>
      {pending && <p role="status">Analizowanie rytmu…</p>}
      {message && <p role="status">{message}</p>}
      {changes.length > 0 && <ol>{changes.map((change, i) =>
        <li key={`${change.at}-${change.bpm}`}>
          <label>Od (s) <input type="number" aria-label={`Czas zmiany ${i + 1} (s)`} min=".001" max={player.duration} step=".001"
            defaultValue={change.at} onBlur={({ target }) => {
              if (target.valueAsNumber !== change.at && (!target.validity.valid || !target.value ||
                !edit(i, { ...change, at: target.valueAsNumber }))) target.value = String(change.at);
            }} /></label>
          <label>BPM <input type="number" aria-label={`Tempo zmiany ${i + 1} (BPM)`} min="30" max="300" step=".1"
            defaultValue={change.bpm} onBlur={({ target }) => {
              if (target.valueAsNumber !== change.bpm && (!target.validity.valid || !target.value ||
                !edit(i, { ...change, bpm: target.valueAsNumber }))) target.value = String(change.bpm);
            }} /></label>
          <IconButton icon={Trash2} label={`Usuń zmianę tempa ${i + 1}`} onClick={() => edit(i)} />
        </li>)}</ol>}
    </div>
  </details>;
}

export const BeatGrid = memo(function BeatGrid({ rhythm, duration }: { rhythm: Rhythm; duration: number }) {
  const ticks = beatTimes(rhythm, duration);
  const skip = Math.max(1, Math.ceil(ticks.length / rhythm.beats / 100));
  let bars = 0;
  return <svg className="beat-grid" aria-hidden="true" width="100%" height="100%">
    {ticks.map(({ time, accent, change }) => {
      if (accent ? bars++ % skip && !change : ticks.length > 100) return null;
      const x = `${time / duration * 100}%`;
      return <line key={time} x1={x} x2={x} y2="100%" stroke={change ? "#ffd078" : accent ? "#70d1bd85" : "#9ba6b844"}
        strokeWidth={change ? 2 : 1} />;
    })}
  </svg>;
});
