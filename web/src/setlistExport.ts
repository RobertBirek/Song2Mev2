import { BlobReader, BlobWriter, TextReader, ZipWriter } from "@zip.js/zip.js";
import { exportWav, volume } from "./audio";
import { loadProjectStems, projectTrackIds, projectTracks } from "./projectAudio";
import type { LyricWord } from "./KaraokePanel";
import offlineKaraoke from "./offlineKaraoke.html?raw";

type Song = Parameters<typeof projectTrackIds>[0] & {
  name: string;
  lyrics?: { words: LyricWord[] } | null;
};

function entryName(name: string, index: number) {
  const safe = name.replace(/\.[^.]+$/, "").replace(/[\u0000-\u001f\u007f<>:"/\\|?*#%]/g, "_").trim();
  const title = Array.from(safe).slice(0, 80).join("").replace(/[. ]+$/, "");
  return `${String(index + 1).padStart(2, "0")} - ${title || "Utwór"}`;
}

// Match song2me.lyrics.to_enhanced_lrc, including rounding half to even.
// Both files in the ZIP must use the same snapshot, even during another PUT.
function enhancedLrc(words: LyricWord[]) {
  const pad = (n: number) => String(n).padStart(2, "0");
  function stamp(seconds: number) {
    const raw = seconds * 100;
    const cs = raw % 2 === .5 ? Math.floor(raw) : Math.round(raw);
    return `${pad(Math.floor(cs / 6000))}:${pad(Math.floor(cs / 100) % 60)}.${pad(cs % 100)}`;
  }
  const lines: string[] = [];
  for (const [i, word] of words.entries()) {
    if (words[i - 1]?.line !== word.line) lines.push(`[${stamp(word.start)}]`);
    else lines[lines.length - 1] += " ";
    lines[lines.length - 1] += `<${stamp(word.start)}>${word.text.trim().replace(/\s+/g, " ")}<${stamp(word.end)}>`;
  }
  return lines.join("\n") + "\n";
}

export async function exportSetlist(
  songs: Song[],
  request: (path: string, init?: RequestInit) => Promise<Response>,
  progress: (message: string) => void,
  matchLevel: boolean,
  signal?: AbortSignal,
) {
  signal?.throwIfAborted();
  const zip = new ZipWriter(new BlobWriter("application/zip"), { level: 0, useWebWorkers: false });
  const playlist = ["#EXTM3U"];
  const offlineSongs: { audio: string; label: string; words: LyricWord[] }[] = [];
  // Only used to decode audio; this context never starts playback.
  const decoder = new OfflineAudioContext(2, 1, 44100);
  try {
    for (const [index, song] of songs.entries()) {
      signal?.throwIfAborted();
      progress(`Przygotowywanie paczki ZIP: ${index + 1}/${songs.length} · ${song.name}`);
      const base = entryName(song.name, index);
      try {
        const ids = projectTrackIds(song);
        const mix = { start: 0, end: 0, master: song.mix?.master, limiter: song.mix?.limiter,
          tracks: projectTracks(song, ids, !song.mix) };
        const audible = ids.filter((id) => volume(mix, id) > 0);
        // A fully muted mix still needs one stem to retain its original duration.
        const buffers = await loadProjectStems(song.id, audible.length ? audible : ids.slice(0, 1), decoder,
          (path) => request(path + (song.refinement?.versions ? "?version=" + song.refinement.versions.selected : ""), { signal, headers: { "X-Song2Me-Layout": String(ids.length) } }), { signal });
        const wav = await exportWav(buffers, mix, false, matchLevel, signal);
        await zip.add(`${base}.wav`, new BlobReader(wav), { signal });
        playlist.push(`${base}.wav`);
        const words = song.lyrics?.words ?? [];
        offlineSongs.push({ audio: `${base}.wav`, label: base, words });
        if (words.length) await zip.add(`${base}.lrc`, new TextReader(enhancedLrc(words)), { signal });
      } catch (problem) {
        signal?.throwIfAborted();
        const detail = problem instanceof Error ? ` ${problem.message}` : "";
        throw new Error(`Nie udało się wyeksportować utworu „${song.name}”.${detail}`);
      }
    }
    await zip.add("setlista.m3u8", new TextReader(`${playlist.join("\n")}\n`), { signal });
    // Keep lyrics and filenames from closing the inline JSON script element.
    const data = JSON.stringify(offlineSongs).replace(/</g, "\\u003c");
    const player = offlineKaraoke.replace("<!-- SETLIST_DATA -->", () => data);
    await zip.add("index.html", new TextReader(player), { signal });
  } catch (problem) {
    await zip.close().catch(() => undefined);
    throw problem;
  }
  return zip.close();
}
