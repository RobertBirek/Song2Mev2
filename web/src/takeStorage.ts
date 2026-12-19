import type { Take } from "./takes";
import type { Progress } from "./vocalCoach";

// Keep names in the keys so listing takes doesn't hydrate minutes of PCM.
export type TakeKey = [project: string, id: string, name: string];

function transact<T>(mode: IDBTransactionMode,
  operation: (store: IDBObjectStore, scores: IDBObjectStore, deleted: IDBObjectStore) => IDBRequest<T>) {
  return new Promise<T>((resolve, reject) => {
    const request = indexedDB.open("song2me-takes", 3);
    request.onupgradeneeded = event => {
      if (event.oldVersion < 1) request.result.createObjectStore("takes");
      if (event.oldVersion < 2) request.result.createObjectStore("scores");
      request.result.createObjectStore("deleted");
    };
    request.onblocked = () => {
      request.onsuccess = () => request.result.close();
      reject(new Error("Zamknij pozostałe karty Song2Me i spróbuj ponownie."));
    };
    request.onerror = () => reject(request.error);
    request.onsuccess = () => {
      const db = request.result;
      let tx: IDBTransaction | undefined;
      try {
        tx = db.transaction(["takes", "scores", "deleted"], mode);
        const result = operation(tx.objectStore("takes"), tx.objectStore("scores"), tx.objectStore("deleted"));
        tx.oncomplete = () => resolve(result.result);
        tx.onabort = () => reject(tx?.error);
      } catch (error) {
        reject(error);
        tx?.abort();
      } finally { db.close(); }
    };
  });
}

const range = (project: string) => IDBKeyRange.bound([project], [project, []]);
const pendingPrefix = "song2me:pending-take-cleanup:";

// Keep a retry request outside IndexedDB in case opening the database itself fails.
export function pendingTakeCleanups(): string[] {
  try {
    return Object.keys(localStorage).filter(key => key.startsWith(pendingPrefix))
      .map(key => key.slice(pendingPrefix.length));
  } catch { return []; }
}

function cleanupPending(project: string) {
  try { return localStorage.getItem(pendingPrefix + project) !== null; }
  catch { return false; }
}

function deletionChannel() {
  try { return new BroadcastChannel("song2me:project-deleted"); }
  catch { return null; }
}

export function onProjectDeleted(listener: (project: string) => void) {
  const channel = deletionChannel();
  if (channel) channel.onmessage = ({ data }) => { if (typeof data === "string") listener(data); };
  const storage = (event: StorageEvent) => {
    if (event.key?.startsWith(pendingPrefix) && event.newValue) listener(event.key.slice(pendingPrefix.length));
  };
  window.addEventListener("storage", storage);
  return () => {
    channel?.close();
    window.removeEventListener("storage", storage);
  };
}

export const listTakes = (project: string) =>
  transact("readonly", store => store.getAllKeys(range(project))) as Promise<TakeKey[]>;
export const readTake = (key: TakeKey) =>
  transact<Take | undefined>("readonly", store => store.get(key));
export const saveTake = async (project: string, take: Take) => {
  const key: TakeKey = [project, crypto.randomUUID(), take.name];
  // The check and the write serialize with clearTakes, even across tabs.
  await transact("readwrite", (store, _, deleted) => {
    const removed = deleted.getKey(project);
    removed.onsuccess = () => {
      if (removed.result !== undefined || cleanupPending(project)) store.transaction.abort();
      else store.add(take, key);
    };
    return removed;
  });
  return key;
};
export const deleteTake = (key: TakeKey) => transact("readwrite", (store, scores) => {
  scores.delete(key);
  return store.delete(key);
});
export async function clearTakes(project: string) {
  const key = pendingPrefix + project;
  // Setting the retry marker notifies other tabs. Fall back if storage is full.
  try { localStorage.setItem(key, "1"); }
  catch {
    const channel = deletionChannel();
    channel?.postMessage(project);
    channel?.close();
  }
  await transact("readwrite", (store, scores, deleted) => {
    deleted.put(true, project);
    scores.delete(range(project));
    return store.delete(range(project));
  });
  try { localStorage.removeItem(key); } catch { /* Retrying is idempotent. */ }
}
export const listScores = (project: string) =>
  transact<Progress[]>("readonly", (_, scores) => scores.getAll(range(project)));
export const saveScore = (key: TakeKey, progress: Progress) => transact("readwrite", (store, scores) => {
  // Don't resurrect a take removed in another tab while the worker was running.
  const found = store.getKey(key);
  found.onsuccess = () => { if (found.result && !cleanupPending(key[0])) scores.put(progress, key); };
  return found;
});
