import type { LyricWord } from "./KaraokePanel";

const registration = navigator.serviceWorker?.register("/sw.js").catch(() => null);

export async function savePractice(id: string, name: string, audio: Blob, words: LyricWord[],
  start: number, end: number, tempo: number, semitones: number) {
  if (!await registration) throw new Error("Ta przeglądarka nie obsługuje ćwiczeń offline.");
  try {
    await Promise.race([navigator.serviceWorker.ready, new Promise((_, reject) => setTimeout(reject, 15000))]);
    if (!await caches.match("/offline.html")) throw new Error();
    await new Promise<void>((resolve, reject) => {
      const request = indexedDB.open("song2me-practice", 1);
      request.onupgradeneeded = () => request.result.createObjectStore("mixes");
      request.onerror = () => reject(request.error);
      request.onsuccess = () => {
        const db = request.result;
        try {
          const tx = db.transaction("mixes", "readwrite");
          tx.oncomplete = () => resolve();
          tx.onabort = () => reject(tx.error);
          tx.objectStore("mixes").put({ name, audio, words, start, end, tempo, semitones }, id);
        } catch (error) { reject(error); }
        finally { db.close(); }
      };
    });
  } catch {
    throw new Error("Nie udało się zapisać miksu offline. Sprawdź połączenie i wolne miejsce w przeglądarce.");
  }
}
