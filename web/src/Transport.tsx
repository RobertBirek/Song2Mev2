import { useEffect, useEffectEvent } from "react";
import { Pause, Play, Repeat2, SkipBack, Volume2, VolumeX } from "lucide-react";
import { IconButton } from "./IconButton";
import type { Mix } from "./audio";

type Props = {
  title: string; mix: Mix; time: number; duration: number; playing: boolean; loop: boolean;
  disabled: boolean; toggle: () => void; seek: (time: number, leaveLoop?: boolean) => void;
  mark: (point: "start" | "end") => void; repeat: () => void;
  volume: (level: number) => void; beginDrag: () => void; endDrag: () => void;
};

export const formatTime = (time: number) => {
  const seconds = Math.floor(time);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
};

export function Transport({ title, mix, time, duration, playing, loop, disabled, toggle, seek, mark,
  repeat, volume, beginDrag, endDrag }: Props) {
  const play = playing ? "Pauza" : "Odtwórz";
  const level = mix.master ?? 1;
  const shortcut = useEffectEvent((event: KeyboardEvent) => {
    if (event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey || event.metaKey ||
      event.shiftKey || (event.key !== " " && event.key !== "MediaPlayPause") || document.querySelector("dialog[open]")) return;
    if (event.target instanceof HTMLElement && (event.target.isContentEditable ||
      event.target.closest("button, a, summary, input, textarea, select, [role=tab], audio, video"))) return;
    event.preventDefault();
    if (!disabled && !event.repeat) toggle();
  });
  useEffect(() => {
    // Let tools such as lyric timing handle Space before the global shortcut.
    const keydown = (event: KeyboardEvent) => shortcut(event);
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, []);

  return <section className="transport" aria-label="Odtwarzacz utworu">
    <span className="transport-title" title={title}>{title}</span>
    <IconButton icon={SkipBack} label="Od początku" onClick={() => seek(0, true)} />
    <IconButton icon={playing ? Pause : Play} label={play} hint={`${play} · Spacja`} className="play-button"
      disabled={disabled} onClick={toggle} />
    <div className="time-display"><strong>{formatTime(time)}</strong><span> / {formatTime(duration)}</span></div>
    <input aria-label="Pozycja odtwarzania" aria-valuetext={`${formatTime(time)} z ${formatTime(duration)}`}
      type="range" min="0" max={duration} step="0.01" value={time} onChange={event => seek(event.target.valueAsNumber)} />
    <div className="loop">
      <IconButton label={`A ${formatTime(mix.start)}`} hint="Ustaw początek pętli" onClick={() => mark("start")}>
        A <strong>{formatTime(mix.start)}</strong>
      </IconButton>
      <IconButton label={`B ${formatTime(mix.end)}`} hint="Ustaw koniec pętli" onClick={() => mark("end")}>
        B <strong>{formatTime(mix.end)}</strong>
      </IconButton>
      <IconButton icon={Repeat2} label="Pętla A–B" aria-pressed={loop} disabled={mix.end - mix.start < 0.05}
        hint={loop ? "Wyłącz pętlę A–B" : "Włącz pętlę A–B"} onClick={repeat} />
    </div>
    <div className="transport-volume">
      <IconButton icon={level ? Volume2 : VolumeX} label="Przywróć głośność miksu"
        hint="Przywróć głośność do 100%" onClick={() => volume(1)} disabled={level === 1} />
      <input id="master-gain" aria-label="Głośność miksu" type="range" min="0" max="1" step="0.01" value={level}
        aria-valuetext={`${Math.round(level * 100)} procent`} onChange={event => volume(event.target.valueAsNumber)}
        onPointerDown={event => { event.currentTarget.setPointerCapture(event.pointerId); beginDrag(); }}
        onLostPointerCapture={endDrag} onPointerCancel={endDrag} onPointerUp={endDrag} />
      <output htmlFor="master-gain">{Math.round(level * 100)}%</output>
    </div>
  </section>;
}
