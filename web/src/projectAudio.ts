import { stems } from "./audio";
import type { Buffers, Mix, Stem, TrackId } from "./audio";

type ProjectAudio = {
  id: string;
  stem_count?: number;
  refinement?: { status: string; versions?: { selected: string } };
  mix: Mix | null;
};

const basicStems: Stem[] = ["vocals", "bass", "drums", "other"];
const detailedStems: Stem[] = ["vocals", "bass", "drums", "guitar", "piano", "other"];

export function projectTrackIds(project: ProjectAudio): TrackId[] {
  if (project.stem_count === 16) {
    return (["a", "b", "c"] as const).flatMap((group) =>
      (group === "a" ? basicStems : detailedStems).map((stem): TrackId => `${group}_${stem}`));
  }
  if (project.stem_count === 2) return ["vocals", "instrumental"];
  return stems.filter((stem) => stem !== "instrumental" &&
    (project.stem_count === 6 || project.refinement?.status === "ready" || (stem !== "guitar" && stem !== "piano")));
}

export function projectTracks(project: ProjectAudio, ids: TrackId[], backingOnly = false): Mix["tracks"] {
  const tracks: Mix["tracks"] = {};
  const saved = project.mix;
  for (const id of ids) {
    const muteGroup = !saved && project.stem_count === 16 && !id.startsWith("a_");
    const muteVocals = backingOnly && (id === "vocals" || id.endsWith("_vocals"));
    tracks[id] = saved?.tracks[id] ?? saved?.tracks.other ?? {
      gain: 1, mute: muteGroup || muteVocals, solo: false,
    };
  }
  return tracks;
}

// Never omit an audible track or one that could silence A through solo.
export function canLoadGroupA(project: ProjectAudio) {
  if (project.stem_count !== 16) return false;
  const ids = projectTrackIds(project);
  const tracks = projectTracks(project, ids);
  return ids.every(id => id.startsWith("a_") || (tracks[id]?.mute && !tracks[id]?.solo));
}

// The worker writes canonical 44-byte PCM16 WAV headers. Some browsers
// divide positive samples by 32767 but negative ones by 32768 on decode.
// Preserve the same unit on both sides of zero so summing stems is exact.
async function decodeStem(audio: BaseAudioContext, data: ArrayBuffer, signal?: AbortSignal) {
  signal?.throwIfAborted();
  const view = new DataView(data);
  if (data.byteLength < 44 || view.getUint32(0) !== 0x52494646 || // RIFF
      view.getUint32(8) !== 0x57415645 || view.getUint32(12) !== 0x666d7420 || // WAVE fmt
      view.getUint32(16, true) !== 16 || view.getUint16(20, true) !== 1 ||
      view.getUint16(22, true) !== 2 || view.getUint32(24, true) !== audio.sampleRate ||
      view.getUint16(32, true) !== 4 || view.getUint16(34, true) !== 16 ||
      view.getUint32(36) !== 0x64617461) { // data
    return audio.decodeAudioData(data);
  }
  const bytes = view.getUint32(40, true);
  if (bytes === 0 || bytes % 4 || data.byteLength < 44 + bytes) throw new Error("Niepełna ścieżka WAV.");
  const output = audio.createBuffer(2, bytes / 4, audio.sampleRate);
  const left = output.getChannelData(0), right = output.getChannelData(1);
  let nextYield = performance.now() + 16;
  for (let start = 0; start < output.length; start += 65536) {
    const end = Math.min(start + 65536, output.length);
    for (let i = start; i < end; i++) {
      left[i] = view.getInt16(44 + 4 * i, true) / 32768;
      right[i] = view.getInt16(46 + 4 * i, true) / 32768;
    }
    if (performance.now() >= nextYield) {
      await new Promise<void>((resolve) => setTimeout(resolve, 0));
      signal?.throwIfAborted();
      nextYield = performance.now() + 16;
    }
  }
  return output;
}

export async function loadProjectStems(
  projectId: string,
  ids: TrackId[],
  audio: BaseAudioContext,
  request: (path: string) => Promise<Response>,
  { progress, unchanged, signal }: {
    progress?: (done: number, stem: TrackId) => void;
    unchanged?: Buffers;
    signal?: AbortSignal;
  } = {},
): Promise<Buffers> {
  const buffers: Buffers = {};
  for (const [index, stem] of ids.entries()) {
    signal?.throwIfAborted();
    progress?.(index, stem);
    const cached = stem === "vocals" || stem === "bass" || stem === "drums" || stem.startsWith("a_")
      ? unchanged?.[stem] : undefined;
    if (cached) buffers[stem] = cached;
    else {
      const response = await request(`/api/projects/${encodeURIComponent(projectId)}/stems/${stem}`);
      buffers[stem] = await decodeStem(audio, await response.arrayBuffer(), signal);
      signal?.throwIfAborted();
    }
    const first = buffers[ids[0]]!, current = buffers[stem]!;
    if (current.length !== first.length || current.sampleRate !== first.sampleRate) {
      throw new Error("Ścieżki mają różną długość lub częstotliwość próbkowania.");
    }
    progress?.(index + 1, stem);
  }
  return buffers;
}
