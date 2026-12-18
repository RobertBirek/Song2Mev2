import { stems } from "./audio";
import type { Buffers, Mix, Stem, TrackId } from "./audio";

type ProjectAudio = {
  id: string;
  stem_count?: number;
  refinement?: { status: string };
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

export async function loadProjectStems(
  projectId: string,
  ids: TrackId[],
  audio: BaseAudioContext,
  request: (path: string) => Promise<Response>,
  progress?: (done: number, stem: TrackId) => void,
  unchanged?: Pick<Buffers, "vocals" | "bass" | "drums">,
): Promise<Buffers> {
  const buffers: Buffers = {};
  for (const [index, stem] of ids.entries()) {
    progress?.(index, stem);
    const cached = stem === "vocals" || stem === "bass" || stem === "drums" ? unchanged?.[stem] : undefined;
    if (cached) buffers[stem] = cached;
    else {
      const response = await request(`/api/projects/${encodeURIComponent(projectId)}/stems/${stem}`);
      buffers[stem] = await audio.decodeAudioData(await response.arrayBuffer());
    }
    const first = buffers[ids[0]]!, current = buffers[stem]!;
    if (current.length !== first.length || current.sampleRate !== first.sampleRate) {
      throw new Error("Ścieżki mają różną długość lub częstotliwość próbkowania.");
    }
    progress?.(index + 1, stem);
  }
  return buffers;
}
