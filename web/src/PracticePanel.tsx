import { useState } from "react";
import type { PracticeSettings } from "./practice";

type Props = {
  disabled: boolean;
  progress: { completed: number; tempo: number; countingIn: boolean } | null;
  start: (settings: PracticeSettings) => void;
  stop: () => void;
};

export function PracticePanel({ disabled, progress, start, stop }: Props) {
  const [countIn, setCountIn] = useState(false);
  return <details>
    <summary>Drabinka tempa</summary>
    <form className="practice-tempo" onSubmit={(event) => {
      event.preventDefault();
      const values = new FormData(event.currentTarget);
      start({
        startPercent: Number(values.get("start")), targetPercent: Number(values.get("target")),
        stepPercent: Number(values.get("step")), repetitions: Number(values.get("repetitions")),
        bpm: countIn ? Number(values.get("bpm")) : null,
      });
    }}>
      <label>Start (%) <input name="start" type="number" min="40" max="100" defaultValue="60" required /></label>
      <label>Cel (%) <input name="target" type="number" min="40" max="100" defaultValue="90" required /></label>
      <label>Krok (pkt proc.) <input name="step" type="number" min="1" max="25" defaultValue="5" required /></label>
      <label>Powtórki na krok <input name="repetitions" type="number" min="1" max="20" defaultValue="3" required /></label>
      <label><input type="checkbox" checked={countIn} onChange={(event) => setCountIn(event.target.checked)} /> Odlicz cztery uderzenia</label>
      {countIn && <label>BPM utworu <input name="bpm" type="number" min="30" max="300" defaultValue="120" required /></label>}
      <button disabled={disabled}>Rozpocznij ćwiczenie</button>
      {progress && <button type="button" onClick={stop}>Zakończ ćwiczenie</button>}
    </form>
    {progress && <div role="status" aria-label="Postęp ćwiczenia">
      {progress.countingIn ? "Odliczanie · " : ""}{Math.round(progress.tempo * 100)}% · Powtórki: {progress.completed}
    </div>}
  </details>;
}
