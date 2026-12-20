import { useEffect, useState } from "react";
import { Trash2 } from "lucide-react";
import { IconButton } from "./IconButton";
import type { Mix } from "./audio";

type Preset = { id: string; name: string; mix: Mix };
type Props = {
  projectId: string;
  mix: Mix;
  busy: boolean;
  request: (path: string, init?: RequestInit) => Promise<Response>;
  onSelect: (mix: Mix) => void;
};

const mutation = { "X-Song2Me-Request": "1" };

export function MixPresets({ projectId, mix, busy, request, onSelect }: Props) {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<Preset[] | null>(null);
  const [name, setName] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const path = `/api/projects/${projectId}/mix-presets`;
  const loaded = items !== null;

  useEffect(() => {
    if (!open || loaded) return;
    const controller = new AbortController();
    setError("");
    void request(path, { signal: controller.signal })
      .then((response) => response.json())
      .then((presets: Preset[]) => { if (!controller.signal.aborted) setItems(presets); })
      .catch(() => { if (!controller.signal.aborted) setError("Nie udało się wczytać zapisanych miksów."); });
    return () => controller.abort();
  }, [open, loaded, path, request]);

  async function change(action: () => Promise<void>) {
    setPending(true);
    setError("");
    try { await action(); }
    catch (problem) { setError(problem instanceof Error ? problem.message : "Operacja nie powiodła się."); }
    finally { setPending(false); }
  }

  const disabled = busy || pending;
  return <details className="saved-fragments" onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>Nazwane miksy</summary>
    <p>Wczytany wariant możesz odsłuchać i zmienić. Eksport setlisty używa miksu zapisanego przyciskiem „Zapisz miks”.</p>
    {error && <p role="alert">{error}</p>}
    {!loaded && !error && <p role="status">Wczytywanie miksów…</p>}
    <form onSubmit={(event) => {
      event.preventDefault();
      if (disabled || !loaded || !name.trim()) return;
      void change(async () => {
        const response = await request(path, {
          method: "POST", headers: { ...mutation, "Content-Type": "application/json" },
          body: JSON.stringify({ name: name.trim(), mix }),
        });
        const preset: Preset = await response.json();
        setItems((current) => [...(current ?? []), preset]);
        setName("");
      });
    }}>
      <label>Nazwa miksu <input value={name} onChange={(event) => setName(event.target.value)} maxLength={80} required /></label>
      <button disabled={disabled || !loaded || !name.trim()}>Zapisz wariant</button>
    </form>
    {!!items?.length && <ul>
      {items.map((preset) => <li key={preset.id}>
        <button type="button" disabled={disabled} onClick={() => onSelect(preset.mix)}>{preset.name}</button>
        <IconButton icon={Trash2} disabled={disabled} label={`Usuń miks: ${preset.name}`}
          onClick={() => void change(async () => {
            await request(`${path}/${preset.id}`, { method: "DELETE", headers: mutation });
            setItems((current) => current?.filter((item) => item.id !== preset.id) ?? []);
          })} />
      </li>)}
    </ul>}
  </details>;
}
