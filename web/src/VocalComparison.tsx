import { apiFetch } from "./Session";
import { type RefObject, useEffect, useRef, useState } from "react";

export type Audition = { start: number; duration: number; similarity: number | null };
type Props = {
  project: string; info: Audition; alternative: boolean; select: (alternative: boolean) => void;
  original: RefObject<HTMLAudioElement | null>; formatTime: (seconds: number) => string;
};

export function VocalComparison({ project, info, alternative, select, original, formatTime }: Props) {
  const player = useRef<{ context: AudioContext; gains: GainNode[]; abort: AbortController } | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "playing" | "error">("idle");

  function stop() {
    const current = player.current;
    player.current = null;
    current?.abort.abort();
    void current?.context.close();
    setState("idle");
  }

  useEffect(() => {
    const audio = original.current;
    audio?.addEventListener("play", stop);
    return () => {
      audio?.removeEventListener("play", stop);
      stop();
    };
  }, [original]);

  useEffect(() => {
    const current = player.current;
    if (!current) return;
    current.gains.forEach((gain, i) =>
      gain.gain.setTargetAtTime(Number(i === Number(alternative)), current.context.currentTime, .005));
  }, [alternative]);

  async function play() {
    original.current?.pause();
    setState("loading");
    const abort = new AbortController();
    try {
      const context = new AudioContext();
      const gains = [context.createGain(), context.createGain()];
      player.current = { context, gains, abort };
      gains.forEach((gain, i) => { gain.gain.value = Number(i === Number(alternative)); });
      await context.resume();
      const buffers = await Promise.all(["a", "b"].map(async variant => {
        const response = await apiFetch(`/api/projects/${project}/audition/${variant}`, { signal: abort.signal });
        if (!response.ok) throw new Error();
        return context.decodeAudioData(await response.arrayBuffer());
      }));
      if (abort.signal.aborted) return;
      const start = context.currentTime + .05;
      buffers.forEach((buffer, i) => {
        const source = context.createBufferSource();
        source.buffer = buffer;
        source.loop = true;
        source.connect(gains[i]).connect(context.destination);
        source.start(start);
      });
      setState("playing");
    } catch {
      if (!abort.signal.aborted) {
        stop();
        setState("error");
      }
    }
  }

  return <div className="audition">
    <strong>Wokal A/B · {formatTime(info.start)} – {formatTime(info.start + info.duration)}</strong>
    <p>{info.similarity === null ? "Za mało wyraźnego wokalu do wiarygodnego porównania." :
      `Podobieństwo sygnałów wynosi ${info.similarity.toLocaleString("pl-PL")} w skali od −1 do 1.`}
      {" "}Posłuchaj obu wersji w pętli. Wybranego modelu użyjesz do całego utworu.</p>
    <button onClick={state === "playing" || state === "loading" ? stop : play}>
      {state === "loading" ? "Anuluj wczytywanie" : state === "playing" ? "Zatrzymaj próbki" : "Odtwórz próbki"}
    </button>
    <button aria-pressed={!alternative} onClick={() => select(false)}>A · HTDemucs</button>
    <button aria-pressed={alternative} onClick={() => select(true)}>B · HTDemucs 6s</button>
    {state === "error" && <p role="alert">Nie udało się odtworzyć próbek. Odśwież listę projektów.</p>}
  </div>;
}
