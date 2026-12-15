import type { Take } from "./takes";
import type { Progress } from "./vocalCoach";

// Keep names in the keys so listing takes doesn't hydrate minutes of PCM.
export type TakeKey = [project: string, id: string, name: string];

function transact<T>(mode: IDBTransactionMode, operation: (store: IDBObjectStore, scores: IDBObjectStore) => IDBRequest<T>) {
  return new Promise<T>((resolve, reject) => {
    const request = indexedDB.open("song2me-takes", 2);
    request.onupgradeneeded = event => {
      if (event.oldVersion < 1) request.result.createObjectStore("takes");
      request.result.createObjectStore("scores");
    };
    request.onerror = () => reject(request.error);
    request.onsuccess = () => {
      const db = request.result;
      try {
        const tx = db.transaction(["takes", "scores"], mode);
        const result = operation(tx.objectStore("takes"), tx.objectStore("scores"));
        tx.oncomplete = () => resolve(result.result);
        tx.onabort = () => reject(tx.error);
      } catch (error) { reject(error); }
      finally { db.close(); }
    };
  });
}

const range = (project: string) => IDBKeyRange.bound([project], [project, []]);
export const listTakes = (project: string) =>
  transact("readonly", store => store.getAllKeys(range(project))) as Promise<TakeKey[]>;
export const readTake = (key: TakeKey) =>
  transact<Take | undefined>("readonly", store => store.get(key));
export const saveTake = async (project: string, take: Take) => {
  const key: TakeKey = [project, crypto.randomUUID(), take.name];
  await transact("readwrite", store => store.add(take, key));
  return key;
};
export const deleteTake = (key: TakeKey) => transact("readwrite", (store, scores) => {
  scores.delete(key);
  return store.delete(key);
});
export const clearTakes = (project: string) => transact("readwrite", (store, scores) => {
  scores.delete(range(project));
  return store.delete(range(project));
});
export const listScores = (project: string) =>
  transact<Progress[]>("readonly", (_, scores) => scores.getAll(range(project)));
export const saveScore = (key: TakeKey, progress: Progress) => transact("readwrite", (store, scores) => {
  // Don't resurrect a take removed in another tab while the worker was running.
  const found = store.getKey(key);
  found.onsuccess = () => { if (found.result) scores.put(progress, key); };
  return found;
});
