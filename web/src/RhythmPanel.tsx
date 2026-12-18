import { memo, useState } from "react";
import type { Player } from "./audio";
import { detectBeat, type Rhythm } from "./beat";

type Props = { player: Player; rhythm: Rhythm; onChange: (value: Rhythm) => void };

export function RhythmPanel({ player, rhythm, onChange }: Props) {
  const [message, setMessage] = useState("");
  const [bpm, setBpm] = useState(String(rhythm.bpm));
  const [anchor, setAnchor] = useState(String(rhythm.anchor));
  function scaleTempo(factor: number) {
    const next = Math.round(rhythm.bpm * factor * 10) / 10;
    setBpm(String(next));
    setMessage("");
    onChange({ ...rhythm, bpm: next });
  }
  function detect() {
    const { drums, a_drums, instrumental, bass } = player.buffers;
    const source = drums ?? a_drums ?? instrumental ?? bass;
    const result = source && detectBeat(source);
    if (!result) {
      setMessage("Brak wyraźnego pulsu. Wpisz BPM i ustaw początek taktu ręcznie.");
      return;
    }
    setBpm(String(result.bpm));
    setAnchor(String(result.anchor));
    onChange({ ...rhythm, ...result, grid: true });
    setMessage(`Szacowane tempo: ${result.bpm} BPM. Sprawdź akcent pierwszej miary.`);
  }
  return <details className="rhythm-panel">
    <summary>Rytm i metronom</summary>
    <div className="practice-tempo">
      <button type="button" onClick={detect}>Wykryj BPM</button>
      <label>BPM utworu <input type="number" min="30" max="300" step="0.1" value={bpm}
        onChange={({ target }) => {
          setBpm(target.value);
          setMessage("");
          if (target.validity.valid && target.value) onChange({ ...rhythm, bpm: target.valueAsNumber });
        }} onBlur={() => setBpm(String(rhythm.bpm))} /></label>
      <button type="button" disabled={rhythm.bpm < 60} onClick={() => scaleTempo(.5)}
        aria-label="Podziel BPM przez dwa">½ BPM</button>
      <button type="button" disabled={rhythm.bpm > 150} onClick={() => scaleTempo(2)}
        aria-label="Podwój BPM">2× BPM</button>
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
      <small>Odsłuch: {Number((rhythm.bpm * player.tempo).toFixed(1))} BPM · klik tylko w odsłuchu</small>
    </div>
    {message && <p role="status">{message}</p>}
  </details>;
}

export const BeatGrid = memo(function BeatGrid({ rhythm, duration }: { rhythm: Rhythm; duration: number }) {
  const beat = 60 / rhythm.bpm;
  const bar = rhythm.beats * beat;
  const spacing = bar * Math.max(1, Math.ceil(duration / bar / 100));
  const lines = (step: number, color: string) => {
    const phase = (rhythm.anchor % step) / duration * 100;
    const end = `calc(${phase}% + 1px)`;
    return `repeating-linear-gradient(90deg,${color} ${phase}% ${end}, transparent ${end} ${phase + step / duration * 100}%)`;
  };
  const layers = [lines(spacing, "#70d1bd85")];
  if (duration / beat <= 100) layers.push(lines(beat, "#9ba6b844"));
  return <div aria-hidden="true" className="beat-grid" style={{ backgroundImage: layers.join(",") }} />;
});
