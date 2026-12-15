import type { Take } from "./takes";

// Keep names in the keys so listing takes doesn't hydrate minutes of PCM.
export type TakeKey = [project: string, id: string, name: string];

function transact<T>(mode: IDBTransactionMode, operation: (store: IDBObjectStore) => IDBRequest<T>) {
  return new Promise<T>((resolve, reject) => {
    const request = indexedDB.open("song2me-takes", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("takes");
    request.onerror = () => reject(request.error);
    request.onsuccess = () => {
      const db = request.result;
      try {
        const tx = db.transaction("takes", mode);
        const result = operation(tx.objectStore("takes"));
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
export const saveTake = (project: string, take: Take) =>
  transact("readwrite", store => store.add(take, [project, crypto.randomUUID(), take.name]));
export const deleteTake = (key: TakeKey) => transact("readwrite", store => store.delete(key));
export const clearTakes = (project: string) => transact("readwrite", store => store.delete(range(project)));
