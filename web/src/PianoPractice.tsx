import { useEffect, useMemo, useRef, useState } from "react";
import { Download, X } from "lucide-react";
import { engrave } from "./pianoNotation";
import { practiceScore, preferences, rates, type Range, type Bars } from "./practiceScore";
import { formats, makeLesson, practiceFile, type Format, type Lesson } from "./practiceExport";
import type { Score } from "./piano";
import "./practice.css";

type Props = {
  score: Score;
  title: string;
  version: string;
  storage: string;
  bars: Bars | null;
  close: () => void;
  download: (b: Blob, n: string) => void;
};
export function PianoPractice({ score, title, version, storage, bars, close, download }: Props) {
  const all = useMemo(() => bars ?? engrave(score, 0), [score, bars]);
  const total = all.starts.length;
  const [range, change] = useState<Range>(() => preferences(storage, total));
  const { first, last, rate } = range;
  const [lesson, setLesson] = useState<Lesson>();
  const [format, choose] = useState<Format>("exercise");
  const [progress, report] = useState<number | null>(null);
  const [message, tell] = useState("");
  const modal = useRef<HTMLDialogElement>(null),
    frame = useRef<HTMLIFrameElement>(null);
  const job = useRef<AbortController | null>(null);
  const busy = progress !== null;
  const bpm = lesson?.source.score.bpm;
  useEffect(() => {
    const el = modal.current!;
    el.showModal();
    return () => {
      el.close();
      job.current?.abort();
    };
  }, []);
  useEffect(() => {
    function escape(e: MessageEvent) {
      if (e.data === "close-piano-practice" && e.source === frame.current?.contentWindow) close();
    }
    window.addEventListener("message", escape);
    return () => window.removeEventListener("message", escape);
  }, [close]);
  useEffect(() => {
    setLesson(undefined);
    tell("");
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const source = practiceScore(score, all, range);
        const result = await makeLesson(
          source,
          title,
          version + " · " + Math.round(rate * 100) + "%",
          controller.signal,
        );
        if (controller.signal.aborted) return;
        setLesson(result);
        try {
          localStorage.setItem(storage, JSON.stringify(range));
        } catch {
          /* no persistent storage */
        }
      } catch (e) {
        if (!controller.signal.aborted) tell(String(e));
        controller.abort();
      }
    }, 140);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [score, all, range, rate, title, version, storage]);

  function update(next: Range) {
    if (busy) return;
    setLesson(undefined);
    change(next);
  }
  function number(which: "first" | "last", value: number) {
    const n = Math.max(1, Math.min(total, Math.round(value)));
    update(
      which === "first"
        ? { ...range, first: n, last: Math.max(last, n) }
        : { ...range, first: Math.min(first, n), last: n },
    );
  }
  async function save() {
    if (!lesson || busy) return;
    const ctrl = new AbortController();
    job.current = ctrl;
    report(0);
    tell("");
    const base = "pianino-" + first + "-" + last + "-" + Number(lesson.source.score.bpm.toFixed(2)) + "bpm";
    try {
      const result = await practiceFile(lesson, format, base, ctrl.signal, report);
      if (!ctrl.signal.aborted) download(result.file, result.name);
    } catch (e) {
      if (!ctrl.signal.aborted) tell("Błąd eksportu. " + String(e));
    } finally {
      if (job.current === ctrl) {
        report(null);
        job.current = null;
      }
    }
  }
  return (
    <dialog className="practice" ref={modal} aria-label="Ćwiczenie na pianino" onCancel={close}>
      <div className="practice-tools">
        <strong>Ćwiczenie</strong>
        <fieldset disabled={busy}>
          {(["first", "last"] as const).map((k) => (
            <label key={k}>
              {k === "first" ? "Od taktu" : "Do taktu"}
              <input
                type="number"
                min={1}
                max={total}
                key={range[k]}
                defaultValue={range[k]}
                onBlur={(e) => {
                  const n = e.currentTarget.valueAsNumber;
                  if (!Number.isFinite(n)) e.currentTarget.value = String(range[k]);
                  else if (n !== range[k]) {
                    number(k, n);
                    e.currentTarget.value = String(Math.max(1, Math.min(total, Math.round(n))));
                  }
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") e.currentTarget.blur();
                }}
              />
            </label>
          ))}
          <button
            aria-pressed={first === 1 && last === total}
            onClick={() => update({ first: 1, last: total, rate })}
          >
            Całość
          </button>
          <label>
            Tempo
            <select value={rate} onChange={(e) => update({ ...range, rate: +e.target.value })}>
              {rates.map((x) => (
                <option key={x} value={x}>
                  {Math.round(x * 100)}%
                </option>
              ))}
            </select>
          </label>
          <span>{bpm ? +bpm.toFixed(2) + " BPM" : ""}</span>
        </fieldset>
        <button className="practice-close" aria-label="Zamknij ćwiczenie" onClick={close}>
          <X size={21} />
        </button>
      </div>
      {message && <div role="alert">{message}</div>}
      {lesson ? (
        <iframe ref={frame} sandbox="allow-scripts" title="Odtwarzacz ćwiczenia" srcDoc={lesson.html} />
      ) : (
        <div className="practice-wait" role="status">
          {message ? "Zmień zakres ćwiczenia." : "Przygotowuję nuty i brzmienie pianina…"}
        </div>
      )}
      <div className="practice-files">
        <span>
          {busy
            ? "Przygotowuję plik · " + progress + "%"
            : format === "exercise"
              ? "Obie ręce → lewa × 2 → obie ręce"
              : "Takty " + first + "–" + last + " · " + version}
        </span>
        <select
          disabled={busy}
          aria-label="Format ćwiczenia"
          value={format}
          onChange={(e) => choose(e.target.value as Format)}
        >
          {Object.entries(formats).map(([v, label]) => (
            <option value={v} key={v}>
              {label}
            </option>
          ))}
        </select>
        {busy ? (
          <button onClick={() => job.current?.abort()}>Anuluj</button>
        ) : (
          <button disabled={!lesson} className="primary icon-button" onClick={save}>
            <Download size={16} />
            Pobierz
          </button>
        )}
      </div>
    </dialog>
  );
}
