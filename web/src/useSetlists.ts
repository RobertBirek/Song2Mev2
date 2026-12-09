import { useEffect, useState } from "react";

type Setlist = { id: string; name: string; project_ids: string[]; revision: number };
type SetlistContent = Pick<Setlist, "name" | "project_ids">;
type Request = (path: string, init?: RequestInit) => Promise<Response>;
const path = "/api/setlists";
const legacyKey = "song2me-setlist";
const selectedKey = "song2me-selected-setlist";
const empty: Setlist = { id: "", name: "Moja setlista", project_ids: [], revision: 0 };

function storedSelection() {
  try { return localStorage.getItem(selectedKey) ?? ""; }
  catch { return ""; }
}

function legacyOrder() {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(legacyKey) ?? "[]");
    if (Array.isArray(stored)) {
      return [...new Set(stored.filter((id): id is string => typeof id === "string" && id.length > 0 && id.length <= 128))];
    }
  } catch { /* Browser storage is optional. */ }
  return [];
}

function save(request: Request, content: SetlistContent, current?: Setlist, legacy = false): Promise<Setlist> {
  const updating = !!current?.id;
  return request(updating ? `${path}/${encodeURIComponent(current.id)}` : path, {
    method: updating ? "PUT" : "POST",
    headers: { "X-Song2Me-Request": "1", "Content-Type": "application/json" },
    body: JSON.stringify(updating ? { ...content, revision: current.revision } : { ...content, legacy }),
  }).then((response) => response.json());
}

export function useSetlists(request: Request) {
  const [lists, setLists] = useState<Setlist[] | null>(null);
  const [selected, setSelected] = useState(storedSelection);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const current = lists?.find(({ id }) => id === selected) ?? lists?.[0] ?? empty;

  function select(id: string) {
    setSelected(id);
    try { localStorage.setItem(selectedKey, id); }
    catch { /* The list remains saved on the server. */ }
  }

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      const loaded: Setlist[] = await (await request(path, { signal: controller.signal })).json();
      const order = legacyOrder();
      if (order.length && !controller.signal.aborted) {
        const imported = await save(request, {
          name: loaded.length ? "Setlista z przeglądarki" : empty.name, project_ids: order,
        }, undefined, true);
        if (controller.signal.aborted) return;
        try { localStorage.removeItem(legacyKey); } catch { /* Import is safe to retry. */ }
        select(imported.id);
        if (!loaded.some(({ id }) => id === imported.id)) loaded.push(imported);
      }
      if (!controller.signal.aborted) setLists(loaded);
    }
    void load().catch(() => {
      if (!controller.signal.aborted) setError("Nie udało się wczytać setlist z serwera.");
    });
    return () => controller.abort();
  }, [request, attempt]);

  async function write(content: SetlistContent, update = false) {
    try {
      const saved = await save(request, content, update ? current : undefined);
      setLists((previous) => {
        const items = previous ?? [];
        return items.some(({ id }) => id === saved.id)
          ? items.map((item) => item.id === saved.id ? saved : item)
          : [...items, saved];
      });
      select(saved.id);
    } catch (problem) {
      // Reload the authoritative order after a possibly concurrent or interrupted save.
      if (update) {
        const response = await request(path).catch(() => null);
        if (response) setLists(await response.json());
      }
      throw problem;
    }
  }

  return { lists, current, select, write, error, retry: () => { setError(""); setAttempt((value) => value + 1); } };
}
