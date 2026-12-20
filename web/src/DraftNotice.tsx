import { useEffect, useMemo, useState } from "react";
import { draftPrefix, missingProjectDrafts, readDrafts, removeDraft, type DraftScope, type LocalDraft } from "./draftStorage";

type Props<T> = {
  scope: DraftScope<T>;
  current?: LocalDraft<T>;
  restore: (draft: LocalDraft<T>) => void;
  disabled: boolean;
};

export function DraftNotice<T>(props: Props<T>) {
  const { current, scope } = props;
  // Edits in the open tab always take precedence, including after switching songs.
  if (current) return current.problem ? <p role="alert">{current.problem}</p> : null;
  return <Recovery key={scope.prefix} {...props} />;
}

export function MissingProjectDrafts({ ids, checking, download }: {
  ids: Set<string>;
  checking: boolean;
  download: (blob: Blob, name: string) => void;
}) {
  const [revision, setRevision] = useState(0);
  const copies = useMemo(() => missingProjectDrafts(ids), [ids, revision]);
  useEffect(() => {
    const refresh = (event: StorageEvent) => {
      if (event.key === null || event.key.startsWith(draftPrefix)) setRevision(n => n + 1);
    };
    window.addEventListener("storage", refresh);
    return () => window.removeEventListener("storage", refresh);
  }, []);
  if (!copies.size) return null;
  return <section aria-label="Szkice spoza biblioteki">
    <h3>Lokalne szkice projektów spoza biblioteki</h3>
    <p>Plik zawiera wszystkie zachowane wersje. Pobranie pozostawia szkice w przeglądarce.</p>
    {Array.from(copies, ([id, copy]) => <div key={id} className="karaoke-word-timing">
      <span className="draft-preview">Projekt {id} · Teksty: {copy.lyrics.length} · Akordy: {copy.harmony.length} · Tabulatury: {copy.tabs.length}</span>
      <button type="button" aria-disabled={checking} onClick={() => {
        if (checking) return;
        const latest = missingProjectDrafts(ids).get(id);
        if (!latest) return setRevision(n => n + 1);
        download(new Blob([JSON.stringify(latest, null, 2)], { type: "application/json" }), `song2me-szkice-${id}.json`);
      }}>Pobierz lokalne szkice (JSON)</button>
    </div>)}
  </section>;
}

function Recovery<T>({ scope, restore, disabled }: Props<T>) {
  const [{ copies, problem }, setResult] = useState(() => readDrafts(scope));
  useEffect(() => {
    const refresh = (event: StorageEvent) => {
      if (event.key === null || event.key.startsWith(scope.prefix)) setResult(readDrafts(scope));
    };
    window.addEventListener("storage", refresh);
    return () => window.removeEventListener("storage", refresh);
  }, [scope]);

  if (!copies.length && !problem) return null;
  return <>
    {problem && <p role="alert">{problem}</p>}
    {copies.length > 0 && <p>W tej przeglądarce jest szkic {scope.name}. Przywrócenie zmieni tylko zawartość edytora.</p>}
    {copies.map(copy => <div key={copy.key} className="karaoke-word-timing">
      <span className="draft-preview">{new Date(copy.updated).toLocaleString("pl-PL")} · {scope.preview(copy.value)}</span>
      <button type="button" disabled={disabled} onClick={() => {
        const latest = readDrafts(scope);
        const selected = latest.copies.find(item => item.key === copy.key);
        if (selected) restore(selected);
        else setResult(latest);
      }}>Przywróć szkic {scope.name}</button>
      <button type="button" disabled={disabled} onClick={() => {
        if (removeDraft(copy.key)) setResult(readDrafts(scope));
        else setResult({ copies, problem: "Nie można usunąć szkicu z pamięci przeglądarki." });
      }}>Odrzuć szkic {scope.name}</button>
    </div>)}
  </>;
}
