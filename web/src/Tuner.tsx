import { useEffect, useRef, useState } from "react";
import { pitchDetector } from "./vocalCoach";

const strings = ["E2", "A2", "D3", "G3", "B3", "E4"];
const midi = [40, 45, 50, 55, 59, 64];
const hz = (note: number) => 440 * 2 ** ((note - 69) / 12);

export function Tuner() {
  const active = useRef<AbortController | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const [locked, setLocked] = useState<number | null>(null);
  const [note, setNote] = useState(0);
  const target = locked ?? midi.reduce((best, n, i) =>
    Math.abs(note - n) < Math.abs(note - midi[best]) ? i : best, 0);
  const cents = Math.round((note - midi[target]) * 100);
  const tuned = Math.abs(cents) <= 5;

  function stop() {
    active.current?.abort();
    active.current = null;
    setEnabled(false);
    setReady(false);
    setNote(0);
  }

  useEffect(() => {
    const hide = () => { if (document.hidden) stop(); };
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", stop);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", stop);
      active.current?.abort();
    };
  }, []);

  async function start() {
    const controller = active.current = new AbortController();
    const { signal } = controller;
    setEnabled(true);
    setError("");
    try {
      const context = new AudioContext({ sampleRate: 44100 });
      signal.addEventListener("abort", () => void context.close());
      await context.resume();
      if (signal.aborted) return;
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
      });
      const release = () => stream.getTracks().forEach(track => track.stop());
      if (signal.aborted) { release(); return; }
      signal.addEventListener("abort", release);
      stream.getAudioTracks()[0].addEventListener("ended", () => {
        stop();
        setError("Utracono połączenie z mikrofonem. Podłącz go i włącz stroik ponownie.");
      }, { signal });
      const analyser = context.createAnalyser();
      analyser.fftSize = 4096;
      context.createMediaStreamSource(stream).connect(analyser);
      const data = new Float32Array(analyser.fftSize);
      const samples = new Float32Array(Math.floor(data.length / 7));
      const rate = context.sampleRate / 7;
      const detect = pitchDetector(rate);
      setReady(true);
      const timer = window.setInterval(() => {
        analyser.getFloatTimeDomainData(data);
        for (let i = 0; i < samples.length; i++) {
          let sum = 0;
          for (let k = 0; k < 7; k++) sum += data[i * 7 + k];
          samples[i] = sum / 7;
        }
        const found = detect(samples, samples.length / (2 * rate));
        setNote(found >= 34 && found <= 70 ? found : 0);
      }, 100);
      signal.addEventListener("abort", () => clearInterval(timer));
    } catch (e) {
      if (signal.aborted) return;
      stop();
      setError(e instanceof DOMException && e.name === "NotAllowedError"
        ? "Zezwól na dostęp do mikrofonu w ustawieniach przeglądarki."
        : "Nie można uruchomić stroika. Sprawdź mikrofon i spróbuj ponownie.");
    }
  }

  return <section className="tuner" aria-label="Stroik gitarowy">
    <button type="button" onClick={enabled ? stop : start}>{enabled ? "Wyłącz" : "Włącz"} stroik</button>
    {error && <p role="alert">{error}</p>}
    {enabled && <>
      <p>Strój standardowy · A4 = 440 Hz. Zdejmij kapodaster. Mikrofon działa lokalnie.</p>
      <div className="tuner-strings">
        <button type="button" aria-pressed={locked === null} onClick={() => setLocked(null)}>Auto</button>
        {strings.map((name, i) => <button key={name} type="button" aria-pressed={locked === i}
          className={note && target === i ? "detected" : ""} onClick={() => setLocked(i)}>{6-i} · {name}</button>)}
      </div>
      <div className="tuner-scale" aria-hidden="true">
        {!!note && <i style={{ left: `${50 + Math.max(-49, Math.min(49, cents))}%` }} />}
      </div>
      <div className="tuner-reading">
        {!ready ? "Zezwól na dostęp do mikrofonu…" : !note ? "Szarpnij jedną pustą strunę" : <>
          <strong>{strings[target]} · {hz(note).toFixed(1)} Hz</strong>
          <span>{cents > 0 ? "+" : ""}{cents} centów</span>
          <b role="status">{tuned ? "Nastrojona" : cents < 0 ? "Za nisko — podwyższ dźwięk" : "Za wysoko — obniż dźwięk"}</b>
        </>}
      </div>
    </>}
  </section>;
}
