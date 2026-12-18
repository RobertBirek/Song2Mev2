import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { currentIndex, type Sheet } from "./songbook";
import { detectChord, timingLabel } from "./liveChord";
import { Tuner } from "./Tuner";

type Props = { markers: Sheet["markers"]; time: number; playing: boolean; tempo: number };
type Result = { sound: string; timing?: { index: number; ms: number } };

export function LiveChords(props: Props) {
  const { markers, time, playing } = props;
  const hasTargets = markers.some(m => m.sound);
  const clock = useRef(props);
  useLayoutEffect(() => { clock.current = props; });
  const session = useRef<AbortController | null>(null);
  const [active, setActive] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result | null>(null);

  function stop(message = "") {
    session.current?.abort();
    session.current = null;
    setActive(false);
    setResult(null);
    setError(message);
  }

  useEffect(() => () => session.current?.abort(), []);
  useEffect(() => { if (!hasTargets) stop(); }, [hasTargets]);

  async function start() {
    const controller = session.current = new AbortController();
    const { signal } = controller;
    setActive(true);
    setError("");
    document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); }, { signal });
    window.addEventListener("pagehide", () => stop(), { signal });
    try {
      const ctx = new AudioContext({ sampleRate: 44100 });
      signal.addEventListener("abort", () => void ctx.close());
      await ctx.resume();
      if (signal.aborted) return;
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
      });
      const release = () => stream.getTracks().forEach(track => track.stop());
      if (signal.aborted) { release(); return; }
      signal.addEventListener("abort", release);
      stream.getAudioTracks()[0].addEventListener("ended", () => stop("Utracono mikrofon. Włącz trenera ponownie."), { signal });
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 8192;
      analyser.smoothingTimeConstant = 0;
      ctx.createMediaStreamSource(stream).connect(analyser);
      const bins = new Float32Array(analyser.frequencyBinCount);
      let previous = clock.current;
      let listeningFrom = previous.time;
      let candidate = "", stable = "", onset = NaN, stableOnset = NaN;
      // A single transition can fill several overlapping FFT windows. Confirm
      // the chord on fresh audio while retaining the original onset for scoring.
      const windowSeconds = analyser.fftSize / ctx.sampleRate;
      let candidateSince = 0;
      let timing: Result["timing"];
      setResult({ sound: "" });
      const timer = window.setInterval(() => {
        const now = clock.current;
        const { time, markers, tempo, playing } = now;
        if (previous.markers !== markers || playing !== previous.playing || tempo !== previous.tempo ||
            time < previous.time || time - previous.time > .3) {
          timing = undefined;
          listeningFrom = time;
          onset = stableOnset = NaN;
        }
        previous = now;
        analyser.getFloatFrequencyData(bins);
        const sound = detectChord(bins, ctx.sampleRate / analyser.fftSize);
        if (candidate !== sound) {
          candidate = sound;
          candidateSince = ctx.currentTime;
          // Estimate entry at the centre of the first matching audio window.
          onset = playing ? time - tempo * windowSeconds / 2 : NaN;
          return;
        }
        if (sound !== stable) {
          if (sound && ctx.currentTime - candidateSince < windowSeconds) return;
          stable = sound;
          stableOnset = onset;
        }
        if (stable && playing && Number.isFinite(stableOnset)) {
          const index = currentIndex(markers, time);
          const next = markers[index + 1];
          const target = markers[index]?.sound !== stable && next?.sound === stable && next.time - time <= .5 * tempo
            ? next : markers[index];
          // Revisit held chords as the marker approaches, but never score
          // an entry before the listening session or across another change.
          if (target?.sound === stable && target.index !== timing?.index &&
              target.time >= listeningFrom - .15 * tempo &&
              stableOnset >= (markers[target.index - 1]?.time ?? -Infinity)) {
            timing = { index: target.index, ms: Math.round(1000 * (stableOnset - target.time) / tempo) };
          }
        }
        setResult(old => old?.sound === stable && old.timing === timing ? old : { sound: stable, timing });
      }, 50);
      signal.addEventListener("abort", () => clearInterval(timer));
    } catch (e) {
      if (!signal.aborted) stop(e instanceof DOMException && e.name === "NotAllowedError"
        ? "Zezwól na dostęp do mikrofonu w przeglądarce."
        : "Nie można włączyć trenera. Sprawdź mikrofon.");
    }
  }

  const index = currentIndex(markers, time);
  const target = markers[index]?.sound;
  const match = result?.sound === target;
  const early = playing && result?.timing?.index === index + 1 && markers[index + 1]?.sound === result?.sound;
  return <>
    {!active && !playing && <Tuner />}
    {hasTargets && <section className="live-chords" aria-label="Trener akordów na żywo">
      <button type="button" onClick={active ? () => stop() : start}>{active ? "Wyłącz" : "Włącz"} trenera akordów</button>
      {error && <span role="alert">{error}</span>}
      {active && <div role="status">
        {!result ? "Czekam na mikrofon…" : !result.sound ? "Zagraj akord" : <>
          <strong>Słyszę {result.sound}</strong>
          <b className={match ? "hit" : ""}>{early ? "Następny akord" : !target ? "Brak wzorca" :
            match ? "Zgodny" : `Inny akord · cel ${target}`}</b>
          {playing && result.timing && (early || (match && result.timing.index === index)) &&
            <span>{timingLabel(result.timing.ms)}</span>}
        </>}
      </div>}
      <small>Mikrofon działa lokalnie. Użyj słuchawek.{active && " Ocena czasu jest przybliżona. W rytmie: ±150 ms."}</small>
    </section>}
  </>;
}
