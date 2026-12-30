import template from "./pianoPractice.html?raw";
import mixer from "./practiceMix.js?raw";
import player from "./practicePlayer.js?raw";
import { pianoMidi } from "./pianoNotation";
import type { Practice } from "./practiceScore";

type Render = { pages: string[]; mobile: string[] };
export type Lesson = {
  source: Practice;
  title: string;
  pages: string[];
  html: string;
  samples: Record<string, string>;
};
export const formats = {
  exercise: "MP3 · cztery przebiegi",
  both: "MP3 · obie ręce",
  left: "MP3 · lewa",
  right: "MP3 · prawa",
  pdf: "PDF",
  offline: "Odtwarzacz offline",
  mid: "MIDI",
  musicxml: "MusicXML",
  zip: "Cały pakiet ZIP",
};
export type Format = keyof typeof formats;

function runWorker<T>(
  worker: Worker,
  data: unknown,
  signal: AbortSignal,
  read: (message: any) => T | undefined,
) {
  return new Promise<T>((resolve, reject) => {
    function cancel() {
      reject(signal.reason);
    }
    signal.addEventListener("abort", cancel, { once: true });
    const failed = () => reject(Error("Nie udało się przygotować materiałów do ćwiczenia."));
    worker.onerror = failed;
    worker.onmessageerror = failed;
    worker.onmessage = ({ data }) => {
      if (data.error) return failed();
      const result = read(data);
      if (result) resolve(result);
    };
    if (signal.aborted) cancel();
    else worker.postMessage(data);
  }).finally(() => worker.terminate());
}
async function instruments(source: Practice, signal: AbortSignal) {
  const samples: Record<string, string> = {};
  const files = [...new Set(source.voices.map((n) => n.file))];
  await Promise.all(
    Array.from({ length: 4 }, async () => {
      while (files.length) {
        const path = files.pop()!;
        const res = await fetch(path, { signal });
        if (!res.ok) throw Error("Nie udało się załadować brzmienia fortepianu.");
        const bytes = new Uint8Array(await res.arrayBuffer());
        let text = "";
        for (let i = 0; i < bytes.length; i += 8192)
          text += String.fromCharCode(...bytes.subarray(i, i + 8192));
        samples[path] = btoa(text);
      }
    }),
  );
  return samples;
}
export async function makeLesson(
  source: Practice,
  title: string,
  version: string,
  signal: AbortSignal,
): Promise<Lesson> {
  const {
    bars,
    voices,
    marks,
    score: { end, beats },
  } = source;
  const [{ pages, mobile }, samples] = await Promise.all([
    runWorker<Render>(
      new Worker(new URL("./pianoRender.worker.ts", import.meta.url), { type: "module" }),
      { xml: source.xml, short: bars.length <= 4 },
      signal,
      (r) => r,
    ),
    instruments(source, signal),
  ]);
  signal.throwIfAborted();
  if (!pages.length) throw Error("Nie udało się złożyć nut.");
  // Never splice a title, SVG or other user data into executable script.
  const payload = JSON.stringify({
    title,
    version,
    bars,
    voices,
    marks,
    end,
    beats,
    samples,
    pages,
    mobile,
  }).replaceAll("<", "\\u003c");
  const html = template
    .replace("/* MIX */", () => mixer)
    .replace("/* PLAYER */", () => player)
    .replace("@@DATA@@", () => payload);
  return { source, title, pages, html, samples };
}
const sequences = { exercise: [0, 2, 2, 0], both: [0], left: [2], right: [1] };
async function mp3(
  lesson: Lesson,
  parts: number[][],
  signal: AbortSignal,
  progress: (value: number) => void,
) {
  const {
    bars,
    voices,
    score: { end, beats },
  } = lesson.source;
  const samples: Record<string, Float32Array> = {};
  const decoder = new OfflineAudioContext(1, 1, 32000);
  for (const [name, text] of Object.entries(lesson.samples)) {
    signal.throwIfAborted();
    const bytes = Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
    samples[name] = (await decoder.decodeAudioData(bytes.buffer)).getChannelData(0);
  }
  return runWorker<Blob[]>(
    new Worker(new URL("./practiceMp3.worker.ts", import.meta.url), { type: "module" }),
    { bars, voices, beats, end, samples, parts },
    signal,
    (r) => {
      if (r.progress !== undefined) progress(r.progress);
      return r.files;
    },
  );
}
export async function practiceFile(
  lesson: Lesson,
  format: Format,
  base: string,
  signal: AbortSignal,
  progress: (n: number) => void,
) {
  const {
    source: { xml, score, bars },
    pages,
    html,
    title,
  } = lesson;
  const simple = async (kind: "pdf" | "mid" | "musicxml" | "offline") => {
    switch (kind) {
      case "pdf": {
        const { sheetPdf } = await import("./pianoPages");
        const doc = await sheetPdf(
          pages,
          score,
          title + " · " + bars[0].number + "–" + bars.at(-1)!.number,
          bars.length <= 4,
        );
        return doc.output("blob");
      }
      case "mid":
        return pianoMidi(score, 0);
      case "musicxml":
        return new Blob([xml], { type: "application/xml" });
      case "offline":
        return new Blob([html], { type: "text/html;charset=utf-8" });
    }
  };
  const suffix = { exercise: "cwiczenie", both: "obie", left: "lewa", right: "prawa" };
  if (format === "zip") {
    const { BlobReader, BlobWriter, ZipWriter, TextReader } = await import("@zip.js/zip.js");
    const zip = new ZipWriter(new BlobWriter("application/zip"), { level: 0, useWebWorkers: false });
    for (const kind of ["pdf", "mid", "musicxml", "offline"] as const) {
      signal.throwIfAborted();
      await zip.add(
        kind === "offline" ? "Start.html" : base + "." + kind,
        new BlobReader(await simple(kind)),
        { signal },
      );
    }
    const license = await fetch("/piano/LICENSE.txt", { signal });
    if (!license.ok) throw Error("Nie udało się pobrać opisów próbek.");
    await zip.add("LICENSE.txt", new TextReader(await license.text()), { signal });
    await zip.add(
      "Instrukcja.txt",
      new TextReader(
        "Rozpakuj pliki i otwórz Start.html w przeglądarce. Po pierwszym pokazie zagraj prawą ręką do lewej. W MP3 z ćwiczeniem usłyszysz obie ręce, dwa razy lewą i znów obie. Przed każdym wejściem jest odliczanie. PDF, MIDI i MusicXML zaczynają się bez odliczania.",
      ),
      { signal },
    );
    const kinds = Object.keys(sequences) as (keyof typeof sequences)[];
    const files = await mp3(
      lesson,
      kinds.map((k) => sequences[k]),
      signal,
      progress,
    );
    for (const [i, kind] of kinds.entries())
      await zip.add(base + "-" + suffix[kind] + ".mp3", new BlobReader(files[i]), { signal });
    return { file: await zip.close(), name: base + ".zip" };
  }
  if (format === "exercise" || format === "left" || format === "right" || format === "both") {
    const [file] = await mp3(lesson, [sequences[format]], signal, progress);
    return { file, name: base + "-" + suffix[format] + ".mp3" };
  }
  return { file: await simple(format), name: base + "." + (format === "offline" ? "html" : format) };
}
