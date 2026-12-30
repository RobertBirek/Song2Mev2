import { BasicPitch, noteFramesToTime, outputToNotesPoly } from "@spotify/basic-pitch";
import { getKernel, loadGraphModel, registerKernel, setBackend, unregisterKernel } from "@tensorflow/tfjs";
import { setWasmPaths } from "@tensorflow/tfjs-backend-wasm";
import wasm from "@tensorflow/tfjs-backend-wasm/dist/tfjs-backend-wasm.wasm?url";
import simd from "@tensorflow/tfjs-backend-wasm/dist/tfjs-backend-wasm-simd.wasm?url";
import threaded from "@tensorflow/tfjs-backend-wasm/dist/tfjs-backend-wasm-threaded-simd.wasm?url";
import model from "@spotify/basic-pitch/model/model.json?url";
import weights from "@spotify/basic-pitch/model/group1-shard1of1.bin?url";
import { suggestPositions } from "./riffs";
import type { Bounds, RiffInstrument, RiffNote } from "./riffs";

const firstModelPitch = 21;
const shortBassNoteFrames = 8;
const clearBassAttack = 0.65;

self.onmessage = async ({ data }: MessageEvent<{ samples: Float32Array; bounds: Bounds; instrument: RiffInstrument | "piano"; full?: boolean }>) => {
  try {
    const { bounds, instrument, samples } = data;
    setWasmPaths({
      "tfjs-backend-wasm.wasm": wasm,
      "tfjs-backend-wasm-simd.wasm": simd,
      "tfjs-backend-wasm-threaded-simd.wasm": threaded,
    });
    await setBackend("wasm");
    // TF.js 3.21's WASM Fill requires a dtype, but signal.frame omits it for padding.
    const fill = getKernel("Fill", "wasm");
    unregisterKernel("Fill", "wasm");
    registerKernel({ ...fill, kernelFunc: (args) => fill.kernelFunc({
      ...args, attrs: { ...args.attrs, dtype: args.attrs?.dtype ?? "float32" },
    }) });
    const pitch = new BasicPitch(loadGraphModel(model, { weightUrlConverter: async () => weights }));
    const frames: number[][] = [], onsets: number[][] = [];
    await pitch.evaluateModel(samples, (f, o) => { frames.push(...f); onsets.push(...o); }, () => {});
    const detected = outputToNotesPoly(frames, onsets);
    // Keep short bass notes when the model also hears a distinct attack.
    // Otherwise an estimated onset can split a single ringing note into several.
    const playable = instrument === "bass" ? detected.filter((note) =>
      note.durationFrames > shortBassNoteFrames ||
      onsets.slice(Math.max(0, note.startFrame - 1), note.startFrame + 2)
        .some((frame) => frame[note.pitchMidi - firstModelPitch] >= clearBassAttack)) : detected;
    const candidates = noteFramesToTime(playable).sort((a, b) => b.amplitude - a.amplitude);
    const melody: typeof candidates = [];
    for (const note of candidates) {
      const duplicate = melody.some(other => {
        const overlap = Math.min(note.startTimeSeconds + note.durationSeconds, other.startTimeSeconds + other.durationSeconds)
          - Math.max(note.startTimeSeconds, other.startTimeSeconds);
        if (note.pitchMidi === other.pitchMidi) return instrument === "piano" ? Math.abs(note.startTimeSeconds - other.startTimeSeconds) < .035 : overlap > 0;
        if (instrument === "piano") return false;
        if (!data.full || instrument === "bass") return overlap > .045;
        // A shorter, weaker octave inside a ringing note is often a partial.
        return note.pitchMidi === other.pitchMidi + 12 && overlap >= .85 * note.durationSeconds
          && note.durationSeconds < .65 * other.durationSeconds && note.amplitude < other.amplitude * .8;
      });
      if (!duplicate) melody.push(note);
    }
    const notes: RiffNote[] = melody
      .flatMap((note) => {
        const time = Math.max(bounds.start, bounds.start + Math.round(note.startTimeSeconds * 1000) / 1000);
        const end = Math.min(bounds.end, bounds.start + Math.round((note.startTimeSeconds + note.durationSeconds) * 1000) / 1000);
        const duration = Number((end - time).toFixed(6));
        return duration >= 0.03 ? [{ time, duration, pitch: note.pitchMidi, string: null, fret: null, ...(instrument === "piano" ? {confidence: Math.min(1, Math.max(0, note.amplitude)), velocity: Math.max(1, Math.min(127, Math.round(note.amplitude * 120)))} : {}) }] : [];
      })
      .sort((a, b) => a.time - b.time || a.pitch - b.pitch);
    self.postMessage({ notes: data.full || instrument === "piano" ? notes : suggestPositions(instrument, notes.slice(0, 600)) });
  } catch (problem) {
    console.error(problem);
    self.postMessage({ error: "Nie udało się rozpoznać nut w tej przeglądarce." });
  }
};
