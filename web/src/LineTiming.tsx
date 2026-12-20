import { useEffect, useEffectEvent, useRef, useState } from "react";
import type { VocalTiming } from "./audio";
import type { LyricWord } from "./KaraokePanel";

type Props = {
  visible: boolean;
  words: LyricWord[];
  duration: number;
  startVocal: () => VocalTiming;
  onApply: (words: LyricWord[]) => void;
};
type Take = { words: LyricWord[]; lines: LyricWord[][]; clock: VocalTiming; marks: number[] };

export function LineTiming({ visible, words, duration, startVocal, onApply }: Props) {
  const active = useRef<Take | null>(null);
  const [recorded, setRecorded] = useState<number | null>(null);
  const [error, setError] = useState("");

  function start() {
    setError("");
    const lines: LyricWord[][] = [];
    for (const [index, word] of words.entries()) {
      const previous = words[index - 1];
      if (!(word.start >= 0 && word.end > word.start && word.end <= duration) ||
          (previous && (word.line < previous.line || word.start < previous.start))) {
        setError("Najpierw popraw kolejność i czasy słów w edytorze.");
        return;
      }
      if (word.line !== previous?.line) lines.push([]);
      lines.at(-1)!.push(word);
    }
    try {
      active.current = { words, lines, clock: startVocal(), marks: [] };
      setRecorded(0);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Nie udało się odtworzyć wokalu.");
    }
  }

  function cancel() {
    active.current?.clock.stop();
    active.current = null;
    setRecorded(null);
    setError("");
  }

  function record(eventTime: number) {
    const take = active.current;
    if (!take || take.marks.length === take.lines.length) return;
    const time = take.clock.position(eventTime);
    if (time === null || time >= duration) {
      cancel();
      setError("Odsłuch wokalu się zakończył. Zacznij wystukiwanie od początku.");
      return;
    }
    const position = Math.floor(time * 1000) / 1000;
    const last = take.marks.at(-1);
    if (last !== undefined && position - last < 0.1) {
      setError("Znacznik jest za blisko poprzedniego. Ten wers nadal czeka na wejście.");
      return;
    }
    setError("");
    take.marks.push(position);
    setRecorded(take.marks.length);
    if (take.marks.length === take.lines.length) take.clock.stop();
  }

  function apply() {
    const take = active.current;
    if (!take || take.marks.length !== take.lines.length) return;
    if (take.words !== words) {
      cancel();
      setError("Tekst zmienił się w trakcie odsłuchu. Wystukaj czasy dla aktualnych wersów.");
      return;
    }
    const adjusted = take.lines.flatMap((line, index) => {
      const origin = line[0].start;
      const start = take.marks[index];
      const limit = take.marks[index + 1] ?? duration;
      const length = Math.max(...line.map((word) => word.end)) - origin;
      // Shift the line as a group; shorten its timings only if it would overlap the next line.
      const scale = Math.min(1, (limit - start) / length);
      return line.map((word) => ({
        ...word, start: start + (word.start - origin) * scale,
        end: Math.min(limit, start + (word.end - origin) * scale),
      }));
    });
    onApply(adjusted);
    cancel();
  }

  const onSpace = useEffectEvent((event: KeyboardEvent) => {
    if (!active.current || event.key !== " " || event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey ||
        event.metaKey || event.shiftKey || document.querySelector("dialog[open]") ||
        event.target instanceof Element && event.target.closest("input, textarea, select, button, a, summary, [contenteditable]")) return;
    if (active.current.marks.length === active.current.lines.length) return;
    event.preventDefault();
    if (!event.repeat) record(event.timeStamp);
  });

  useEffect(() => {
    if (!visible) {
      // An unfinished take depends on the running clock. Finished marks can still be applied.
      const take = active.current;
      if (take && take.marks.length < take.lines.length) cancel();
      return;
    }
    const keydown = (event: KeyboardEvent) => onSpace(event);
    document.addEventListener("keydown", keydown);
    return () => {
      document.removeEventListener("keydown", keydown);
      active.current?.clock.stop();
    };
  }, [visible]);

  const take = active.current;
  const line = recorded === null ? undefined : take?.lines[recorded];
  return <section className="karaoke-word-timing" aria-label="Wystukiwanie wersów">
    {recorded === null ? <button type="button" onClick={start}>Wystukaj czasy wersów</button> : <>
      {line ? <>
        <p>Wciśnij spację przy wejściu wersu {recorded + 1} z {take?.lines.length}.</p>
        <strong role="status">{line.map((word) => word.text).join(" ")}</strong>
        <button type="button" onClick={(event) => record(event.timeStamp)}>Zaznacz wejście</button>
      </> : <button type="button" onClick={apply}>Zastosuj czasy</button>}
      <button type="button" onClick={cancel}>Anuluj wystukiwanie</button>
    </>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
