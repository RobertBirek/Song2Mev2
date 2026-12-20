import { useState } from "react";
import { ArrowDown, ArrowUp, ListMinus, Copy, Pencil } from "lucide-react";
import { IconButton } from "./IconButton";

type ProjectChoice = { id: string; name: string };
type Entry = ProjectChoice & { status: string | null; mixSaved: boolean; lyricsSaved: boolean };
export type SetlistTarget = "mix" | "lyrics" | "source";
type Props = {
  lists: ProjectChoice[];
  current: ProjectChoice;
  onSelect: (id: string) => void;
  onSaveList: (name: string, mode: "new" | "copy" | "rename") => void;
  available: ProjectChoice[];
  entries: Entry[];
  activeId?: string;
  busy: boolean;
  onChange: (ids: string[]) => void;
  onOpen: (id: string, target?: SetlistTarget) => void;
  onExport: (matchLevel: boolean) => void;
};

const trackStatus: Record<string, string> = {
  ready: "Ścieżki gotowe",
  uploaded: "Ścieżki nieprzygotowane",
  queued: "Separacja w kolejce",
  running: "Trwa separacja ścieżek",
  failed: "Separacja nie powiodła się",
};

export function Setlist({ lists, current, onSelect, onSaveList, available, entries, activeId, busy, onChange, onOpen, onExport }: Props) {
  const [candidate, setCandidate] = useState("");
  const [name, setName] = useState("");
  const [matchLevel, setMatchLevel] = useState(false);
  const ids = entries.map(({ id }) => id);
  const canAdd = available.some(({ id }) => id === candidate);
  const firstReady = entries.find(({ status }) => status === "ready");

  function move(index: number, direction: -1 | 1) {
    const reordered = [...ids];
    const target = index + direction;
    [reordered[index], reordered[target]] = [reordered[target], reordered[index]];
    onChange(reordered);
  }

  return <section className="projects-view">
    <div className="page-intro">
      <span className="section-kicker">KARAOKE</span>
      <h2>Kolejność utworów</h2>
      <p>Dodaj gotowe projekty i ustaw kolejność. Zmiany zapisują się na serwerze.</p>
    </div>
    <div className="library-card setlist-card">
      <div className="setlist-controls">
        <label>Aktywna setlista <select value={current.id} disabled={busy || !lists.length}
          onChange={(event) => onSelect(event.target.value)}>
          {(lists.length ? lists : [current]).map((list) => <option key={list.id} value={list.id}>{list.name}</option>)}
        </select></label>
      </div>
      <form className="setlist-controls" onSubmit={(event) => {
        event.preventDefault();
        if (name.trim() && !busy) onSaveList(name.trim(), "new");
      }}>
        <label>Nazwa setlisty <input value={name} onChange={(event) => setName(event.target.value)} maxLength={80} required /></label>
        <button disabled={busy || !name.trim()}>Utwórz pustą</button>
        {current.id && <>
          <IconButton label="Kopiuj setlistę" icon={Copy} disabled={busy || !name.trim()} onClick={() => onSaveList(name.trim(), "copy")}>Kopiuj setlistę</IconButton>
          <IconButton label="Zmień nazwę" icon={Pencil} disabled={busy || !name.trim()} onClick={() => onSaveList(name.trim(), "rename")}>Zmień nazwę</IconButton>
        </>}
      </form>
      <form className="setlist-controls" onSubmit={(event) => {
        event.preventDefault();
        if (!canAdd || busy) return;
        onChange([...ids, candidate]);
        setCandidate("");
      }}>
        <label>Gotowy projekt <select disabled={busy} value={canAdd ? candidate : ""} onChange={(event) => setCandidate(event.target.value)}>
          <option value="">{available.length ? "Wybierz utwór" : "Brak projektów do dodania"}</option>
          {available.map(({ id, name }) => <option value={id} key={id}>{name}</option>)}
        </select></label>
        <button type="submit" disabled={!canAdd || busy}>Dodaj do setlisty</button>
      </form>
      {entries.length === 0 ? <p>Setlista jest pusta.</p> : <>
        <h3>Sprawdzenie przed występem</h3>
        <p>Brak tekstu lub miksu nie blokuje odtwarzania. Setlista pomija tylko utwory bez gotowych ścieżek.</p>
        <ol className="setlist-entries" aria-label="Utwory w setliście">
          {entries.map(({ id, name, status, mixSaved, lyricsSaved }, index) => <li key={id}>
            {status === "ready" ? <button type="button" aria-current={id === activeId ? "true" : undefined}
              disabled={busy} onClick={() => onOpen(id)}>{name}</button> : <strong>{name}</strong>}
            <div className="setlist-controls">
              <IconButton icon={ArrowUp} disabled={busy || index === 0} label={`Przenieś ${name} wyżej`} onClick={() => move(index, -1)} />
              <IconButton icon={ArrowDown} disabled={busy || index === entries.length - 1} label={`Przenieś ${name} niżej`} onClick={() => move(index, 1)} />
              <IconButton icon={ListMinus} disabled={busy} label={`Usuń ${name} z setlisty`}
                onClick={() => onChange(ids.filter((item) => item !== id))} />
            </div>
            <div className="setlist-checks">
              <span className={status === "ready" ? "setlist-ok" : "setlist-missing"}>
                {status ? trackStatus[status] ?? "Ścieżki jeszcze niegotowe" : "Projekt niedostępny"}
              </span>
              {status === "ready" ? <>
                <span className={mixSaved ? "setlist-ok" : "setlist-missing"}>
                  {mixSaved ? "Miks zapisany" : "Brak zapisanego miksu"}
                </span>
                <span className={lyricsSaved ? "setlist-ok" : "setlist-missing"}>
                  {lyricsSaved ? "Tekst karaoke zapisany" : "Brak tekstu karaoke"}
                </span>
                {!mixSaved && <button type="button" disabled={busy} onClick={() => onOpen(id, "mix")}>Ustaw miks</button>}
                {!lyricsSaved && <button type="button" disabled={busy} onClick={() => onOpen(id, "lyrics")}>Uzupełnij tekst</button>}
              </> : status && <button type="button" disabled={busy}
                onClick={() => onOpen(id, "source")}>Sprawdź separację</button>}
            </div>
          </li>)}
        </ol>
         <div className="setlist-controls">
           <button type="button" className="primary" disabled={busy || !firstReady}
             onClick={() => { if (firstReady) onOpen(firstReady.id); }}>Rozpocznij setlistę</button>
           <button type="button" disabled={busy || !firstReady} onClick={() => onExport(matchLevel)}>Pobierz paczkę ZIP</button>
           <label><input type="checkbox" checked={matchLevel} disabled={busy || !firstReady}
             onChange={(event) => setMatchLevel(event.target.checked)} /> Wyrównaj głośność podkładów</label>
         </div>
         <small>Duża paczka ZIP wymaga dodatkowej pamięci. Przed eksportem możesz zamknąć projekt w studiu.</small>
         <p>Rozpakuj ZIP i otwórz <code>index.html</code>, aby uruchomić karaoke bez internetu. W paczce są też WAV, zapisane teksty LRC i playlista. Bez zapisanego miksu eksport wycisza wokal.</p>
      </>}
    </div>
  </section>;
}
