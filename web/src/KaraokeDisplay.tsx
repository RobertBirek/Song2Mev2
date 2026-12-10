import { useEffect, useState } from "react";
import type { LyricWord } from "./KaraokePanel";
import { legAt, loopPosition } from "./practice";
import type { PracticePlayback } from "./practice";

export type KaraokeFrame = {
  words: LyricWord[];
  title: string;
  loading?: boolean;
  position: number;
  playing: boolean;
  sentAt: number;
  duration: number;
  tempo?: number;
  loop: [number, number] | null;
  practice?: PracticePlayback;
};

function frameTime(frame: KaraokeFrame, now: number) {
  if (frame.playing && frame.practice?.legs.length) {
    const { clock, start, end, legs } = frame.practice;
    const audioTime = (now - clock) / 1000;
    return loopPosition(legAt(legs, audioTime), start, end, audioTime);
  }
  let time = frame.position + (frame.playing ? Math.max(0, now - frame.sentAt) / 1000 * (frame.tempo ?? 1) : 0);
  if (frame.playing && frame.loop && time >= frame.loop[1]) {
    const [start, end] = frame.loop;
    time = start + (time - start) % (end - start);
  }
  return Math.min(time, frame.duration);
}

export function KaraokeDisplay({ channelId }: { channelId: string }) {
  const [frame, setFrame] = useState<KaraokeFrame | null>(null);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const channel = new BroadcastChannel(`song2me-karaoke-${channelId}`);
    channel.onmessage = (event: MessageEvent<KaraokeFrame>) => setFrame(event.data);
    const tick = window.setInterval(() => setNow(Date.now()), 50);
    return () => { channel.close(); window.clearInterval(tick); };
  }, [channelId]);
  const time = frame ? frameTime(frame, now) : 0;
  const words = frame?.words ?? [];
  const current = words.findIndex((word) => word.start <= time && time < word.end);
  const upcoming = words.findIndex((word) => word.start > time);
  const line = current >= 0 ? words[current].line : upcoming >= 0 ? words[upcoming].line : words.at(-1)?.line;
  const currentLine = words.filter((word) => word.line === line);
  const nextLineId = words.find((word) => word.line > (line ?? -1))?.line;
  const nextLine = words.filter((word) => word.line === nextLineId);
  const countdown = current < 0 && upcoming >= 0 ? words[upcoming].start - time : 0;
  return <main className="karaoke-screen">
    <header className="karaoke-screen-top">
      <span>SONG2ME · KARAOKE</span><strong>{frame?.title || "Oczekiwanie na mikser…"}</strong>
      <button onClick={() => void document.documentElement.requestFullscreen().catch(() => undefined)}>Pełny ekran</button>
    </header>
    <div className="karaoke-screen-body">
      {!frame?.title && <p>Otwórz projekt w oknie prowadzącego.</p>}
      {frame?.loading && <p>Wczytywanie utworu…</p>}
      {frame?.title && !frame.loading && !words.length && <p>Brak przygotowanego tekstu.</p>}
      {frame && words.length > 0 && <>
        <p className="karaoke-countdown">{countdown >= 3 ? `Wejście za ${Math.ceil(countdown)} s` : "\u00a0"}</p>
        <p className="karaoke-current" aria-label="Bieżący wers">
          {currentLine.map((word, index) => <span key={index} className={word.start <= time && time < word.end ? "karaoke-active" : ""}>{word.text} </span>)}
        </p>
        <p className="karaoke-next">{nextLine.map((word) => word.text).join(" ")}</p>
      </>}
    </div>
    <footer>{frame?.playing ? "ODTWARZANIE" : "PAUZA"} · Dźwięk odtwarzany jest tylko w oknie prowadzącego</footer>
  </main>;
}
