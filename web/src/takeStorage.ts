import type { Take } from "./takes";
import type { Progress } from "./vocalCoach";

// Keep names in the keys so listing takes doesn't hydrate minutes of PCM.
export type TakeKey = [project: string, id: string, name: string];

const database = "song2me-takes";
const blockedProjects = new Set<string>();

function transact<T>(mode: IDBTransactionMode,
  operation: (store: IDBObjectStore, scores: IDBObjectStore, deleted: IDBObjectStore) => IDBRequest<T>) {
  return new Promise<T>((resolve, reject) => {
    const request = indexedDB.open(database, 3);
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

function writeBlocked(project: string) {
  if (blockedProjects.has(project)) return true;
  try { return localStorage.getItem(pendingPrefix + project) !== null; }
  catch { return false; }
}

function deletionChannel() {
  try { return new BroadcastChannel("song2me:project-deleted"); }
  catch { return null; }
}

async function recoverCleanups(notify: (project: string) => void) {
  // Avoid creating or upgrading a recording database just to check the retry queue.
  const databases = await indexedDB.databases?.();
  if (databases && !databases.some(db => db.name === database && db.version === 3)) return;
  // Only array keys are retry requests. Permanent deletion markers have string keys.
  const pending = await transact<string[]>("readonly", (_, __, deleted) => deleted.getAll(range("pending")));
  await Promise.all(pending.map(project => {
    notify(project);
    return purge(project);
  }));
}

export function onProjectDeleted(listener: (project: string) => void) {
  const receive = (project: string) => {
    blockedProjects.add(project);
    listener(project);
  };
  const channel = deletionChannel();
  if (channel) channel.onmessage = ({ data }) => { if (typeof data === "string") receive(data); };
  const storage = (event: StorageEvent) => {
    if (event.key?.startsWith(pendingPrefix) && event.newValue) receive(event.key.slice(pendingPrefix.length));
  };
  window.addEventListener("storage", storage);
  void recoverCleanups(receive).catch(() => { /* An aborted cleanup keeps its marker for the next launch. */ });
  return () => {
    channel?.close();
    window.removeEventListener("storage", storage);
  };
}

export const listTakes = (project: string) =>
  transact("readonly", store => store.getAllKeys(range(project))) as Promise<TakeKey[]>;
export const readTake = (key: TakeKey) =>
  transact<Take | undefined>("readonly", store => store.get(key));

export class ProjectDeletedError extends Error {}

export async function projectWasDeleted(project: string) {
  if (writeBlocked(project)) return true;
  try {
    const key = await transact("readonly", (_, __, deleted) => deleted.getKey(project));
    return key !== undefined;
  } catch {
    // Recording to memory and downloading a WAV still work without IndexedDB.
    return false;
  }
}

export const saveTake = async (project: string, take: Take) => {
  const key: TakeKey = [project, crypto.randomUUID(), take.name];
  let blocked = false;
  // The check and the write serialize with clearTakes, even across tabs.
  await transact("readwrite", (store, _, deleted) => {
    const removed = deleted.getKey(project);
    removed.onsuccess = () => {
      blocked = removed.result !== undefined || writeBlocked(project);
      if (!blocked) store.add(take, key);
    };
    return removed;
  });
  if (blocked) throw new ProjectDeletedError();
  return key;
};
export const deleteTake = (key: TakeKey) => transact("readwrite", (store, scores) => {
  scores.delete(key);
  return store.delete(key);
});
function purge(project: string) {
  return transact("readwrite", (store, scores, deleted) => {
    deleted.put(true, project);
    deleted.delete(["pending", project]);
    scores.delete(range(project));
    return store.delete(range(project));
  });
}

export async function clearTakes(project: string) {
  blockedProjects.add(project);
  const key = pendingPrefix + project;
  // Setting the retry marker notifies other tabs. Fall back if storage is full.
  try { localStorage.setItem(key, "1"); }
  catch {
    const channel = deletionChannel();
    channel?.postMessage(project);
    channel?.close();
    // Commit the block and the retry request before the larger delete can roll back.
    try {
      await transact("readwrite", (_, __, deleted) => {
        deleted.put(true, project);
        return deleted.put(project, ["pending", project]);
      });
    } catch { /* Deleting PCM may still succeed when there is no space for a new key. */ }
  }
  await purge(project);
  try { localStorage.removeItem(key); } catch { /* Retrying is idempotent. */ }
}
export const listScores = (project: string) =>
  transact<Progress[]>("readonly", (_, scores) => scores.getAll(range(project)));
export const saveScore = (key: TakeKey, progress: Progress) => transact("readwrite", (store, scores, deleted) => {
  // Don't resurrect a take removed in another tab while the worker was running.
  const removed = deleted.getKey(key[0]);
  const found = store.getKey(key);
  found.onsuccess = () => {
    if (found.result && removed.result === undefined && !writeBlocked(key[0])) scores.put(progress, key);
  };
  return found;
});
