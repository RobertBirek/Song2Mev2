import { memo, useCallback, useEffect, useMemo, useState } from "react";
import type { VocalTiming } from "./audio";
import { LineTiming } from "./LineTiming";
import { Headphones, MonitorPlay, Save } from "lucide-react";
import { IconButton } from "./IconButton";
import { alignVocals } from "./musicTiming";
import { DraftNotice } from "./DraftNotice";
import type { ProjectDraft } from "./useProjectDrafts";

export type LyricWord = { text: string; start: number; end: number; line: number };
type Job = { status: string; error: string | null; result: { words: LyricWord[] } | null };
type Props = {
  visible: boolean;
  vocals?: AudioBuffer;
  projectId: string;
  words: LyricWord[];
  edits: ProjectDraft<LyricWord[]>;
  onSaved: (projectId: string, words: LyricWord[]) => void;
  duration: number;
  previewVocal: (start: number, end: number, exact?: boolean) => void;
  startVocalTiming: () => VocalTiming;
  openDisplay: () => void;
  request: (path: string, init?: RequestInit) => Promise<Response>;
};

const mutation = { "X-Song2Me-Request": "1" };
const pageSize = 50;
const normalize = (text: string) => text.toLocaleLowerCase().replace(/[^\p{L}\p{N}]/gu, "");

function compareWords(words: LyricWord[], reference: string[]) {
  const n = words.length, m = reference.length;
  if (!m || (n + 1) * (m + 1) > 1_000_000) return null;
  const costs = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = 0; i <= n; i++) costs[i][0] = i;
  for (let j = 0; j <= m; j++) costs[0][j] = j;
  for (let i = 1; i <= n; i++) for (let j = 1; j <= m; j++) {
    const difference = normalize(words[i - 1].text) === normalize(reference[j - 1]) ? 0 : 1;
    costs[i][j] = Math.min(costs[i - 1][j - 1] + difference, costs[i - 1][j] + 1, costs[i][j - 1] + 1);
  }
  const different = new Array<boolean>(n).fill(false);
  const missing: string[] = [];
  let i = n, j = m;
  while (i || j) {
    const same = i > 0 && j > 0 && normalize(words[i - 1].text) === normalize(reference[j - 1]);
    if (i && j && same && costs[i][j] === costs[i - 1][j - 1]) { i--; j--; }
    else if (i && j && costs[i][j] === costs[i - 1][j - 1] + 1) { different[--i] = true; j--; }
    else if (i && costs[i][j] === costs[i - 1][j] + 1) { different[--i] = true; }
    else { missing.unshift(reference[--j]); }
  }
  return { different, missing };
}

const WordRows = memo(function WordRows({ words, offset, different, edit, listen }: {
  words: LyricWord[]; offset: number; different?: boolean[];
  edit: (index: number, patch: Partial<LyricWord>) => void;
  listen: (index: number) => void;
}) {
  return <div key={offset} className="karaoke-editor">{words.slice(offset, offset + pageSize).map((word, i) => {
    const index = offset + i;
    return <div className="karaoke-word-row" key={index}>
      <label>Słowo {index + 1}<input aria-label={`Słowo ${index + 1}`} aria-invalid={different?.[index]} maxLength={200} value={word.text} onChange={(event) => edit(index, { text: event.target.value })} /></label>
      <label>Początek<input aria-label={`Początek ${index + 1}`} type="number" step="0.01" min="0" value={word.start} onChange={(event) => edit(index, { start: Number(event.target.value) })} /></label>
      <label>Koniec<input aria-label={`Koniec ${index + 1}`} type="number" step="0.01" min="0" value={word.end} onChange={(event) => edit(index, { end: Number(event.target.value) })} /></label>
      <label>Wers<input aria-label={`Wers ${index + 1}`} type="number" step="1" min="0" value={word.line} onChange={(event) => edit(index, { line: Number(event.target.value) })} /></label>
      <IconButton icon={Headphones} label={`Odsłuchaj słowo ${index + 1}`} onClick={() => listen(index)} />
    </div>;
  })}</div>;
});

export function KaraokePanel({ projectId, words, edits, onSaved, duration, previewVocal, startVocalTiming, openDisplay, request, vocals, visible }: Props) {
  const [proposal, setProposal] = useState<{ source: LyricWord[]; adjusted: LyricWord[]; offset: number } | null>(null);
  const adjusted = proposal?.source === words ? proposal.adjusted : null;
  const corrections = useMemo(() => adjusted?.flatMap((word, i) => word === words[i] ? [] : [i]) ?? [], [adjusted, words]);
  const choices = useMemo(() => corrections.map((index, i) =>
    <option key={index} value={i}>{index + 1}. {words[index].text.slice(0, 20)}</option>), [corrections, words]);
  const [choice, setChoice] = useState(0);
  const [job, setJob] = useState<Job | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [running, setBusy] = useState(false);
  const busy = running || edits.saving;
  const setWords = edits.edit;
  const [reference, setReference] = useState("");
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const [page, setPage] = useState(0);
  const pages = Math.ceil(words.length / pageSize);
  const currentPage = Math.max(0, Math.min(page, pages - 1));
  const [confirmed, setConfirmed] = useState<LyricWord[] | null>(null);
  const selectedWord = selectedIndex === null ? undefined : words[selectedIndex];
  const referenceWords = useMemo(() => reference.trim().split(/\s+/u).filter(Boolean), [reference]);
  const comparison = useMemo(() => compareWords(words, referenceWords), [words, referenceWords]);

  useEffect(() => {
    if (!visible) return;
    let active = true;
    const fetchJob = async () => {
      try {
        const result = await (await request(`/api/projects/${projectId}/lyrics/transcription`)).json() as Job;
        if (active) setJob(result);
      } catch {
        if (active) setError("Nie udało się sprawdzić stanu transkrypcji.");
      }
    };
    void fetchJob();
    const timer = window.setInterval(() => void fetchJob(), 3000);
    return () => { active = false; window.clearInterval(timer); };
  }, [projectId, request, visible]);

  async function run(task: () => Promise<void>) {
    setBusy(true); setError(""); setMessage(""); setConfirmed(null);
    try { await task(); }
    catch (problem) { setError(problem instanceof Error ? problem.message : "Operacja nie powiodła się."); }
    finally { setBusy(false); }
  }

  const edit = useCallback((index: number, patch: Partial<LyricWord>) => {
    setMessage("");
    setWords(words.map((word, i) => i === index ? { ...word, ...patch } : word));
  }, [words, setWords]);

  const listen = useCallback((index: number) => {
    setSelectedIndex(index);
    setError("");
    const { start, end } = words[index];
    try { previewVocal(start, end); }
    catch (problem) { setError(problem instanceof Error ? problem.message : "Nie udało się odtworzyć wokalu."); }
  }, [words, previewVocal]);

  function showPage(index: number) {
    setPage(index);
    setSelectedIndex(null);
  }

  function timingButtons(index: number, word: LyricWord, edge: "start" | "end") {
    const label = edge === "start" ? "początek" : "koniec";
    return <div><span>{edge === "start" ? "Początek" : "Koniec"}: {word[edge].toFixed(2)} s</span>
      {[-0.1, 0.1].map((delta) => {
        const value = Number((word[edge] + delta).toFixed(3));
        const start = edge === "start" ? value : word.start;
        const end = edge === "end" ? value : word.end;
        const valid = start >= (words[index - 1]?.start ?? 0) && start <= (words[index + 1]?.start ?? duration)
          && start < end && end <= duration;
        const shift = delta < 0 ? "−0,1 s" : "+0,1 s";
        return <button type="button" key={delta} disabled={!valid} aria-label={`Przesuń ${label} o ${shift}`}
          onClick={() => edit(index, { [edge]: value })}>{shift}</button>;
      })}
    </div>;
  }

  return <section className="karaoke-panel" aria-label="Panel karaoke">
    <div className="karaoke-header">
      <div><span className="section-label">TEKST I EKRAN PUBLICZNOŚCI</span><h2>Karaoke</h2></div>
      <IconButton icon={MonitorPlay} label="Otwórz ekran karaoke" className="primary" onClick={openDisplay}>Otwórz ekran karaoke</IconButton>
    </div>
    <DraftNotice {...edits.recovery} disabled={busy} restore={draft => {
      edits.recovery.restore(draft);
      setMessage("");
      showPage(0);
    }} />
    <p>Tekst jest propozycją: śpiew, chórki i cisza mogą powodować błędy. Sprawdź słowa i czasy przed występem.</p>
    <div className="karaoke-actions">
      <button type="button" disabled={busy || job?.status === "queued" || job?.status === "running"} onClick={() => void run(async () => {
        await request(`/api/projects/${projectId}/lyrics/transcribe`, { method: "POST", headers: mutation });
        setJob({ status: "queued", error: null, result: null });
        setMessage("Transkrypcja jest w kolejce.");
      })}>Przygotuj tekst</button>
      {job?.status === "ready" && job.result && <button type="button" disabled={busy || !job.result.words.length} onClick={() => {
        if (edits.recovery.current && !window.confirm("Zastąpić bieżący szkic tekstu i jego lokalną kopię propozycją transkrypcji?")) return;
        setWords(job.result!.words); showPage(0); setMessage("Wczytano propozycję. Sprawdź ją przed zapisaniem.");
      }}>Wczytaj propozycję</button>}
      <IconButton icon={Save} label="Zapisz tekst" disabled={busy || !words.length} onClick={() => void run(async () => {
        await edits.save(words, async () => {
          await request(`/api/projects/${projectId}/lyrics`, { method: "PUT", headers: { ...mutation, "Content-Type": "application/json" }, body: JSON.stringify({ words }) });
          onSaved(projectId, words);
        });
        setConfirmed(words);
      })}>Zapisz tekst</IconButton>
      {words.length > 0 && <a href={`/api/projects/${projectId}/lyrics.lrc`} download>Pobierz zapisany Enhanced LRC</a>}
    </div>
    {(job?.status === "queued" || job?.status === "running") && <p role="status">{job.status === "queued" ? "Tekst czeka w kolejce." : "Trwa transkrypcja wokalu."}</p>}
    {job?.status === "failed" && <p role="alert">{job.error || "Transkrypcja nie powiodła się."}</p>}
    {job?.status === "ready" && !job.result?.words.length && <p role="status">Transkrypcja nie zawiera słów.</p>}
    {edits.value && <p role="status">Niezapisane zmiany tekstu.</p>}
    {confirmed === words && !edits.value && <p role="status">Zapisano tekst karaoke.</p>}
    {message && <p role="status">{message}</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {!!words.length && vocals && <div className="karaoke-word-timing">
      <button disabled={busy} onClick={() => {
        setMessage(""); setError(""); setChoice(0);
        setProposal({ source: words, ...alignVocals(vocals, words) });
      }}>Dopasuj do wokalu</button>
      <small>Sprawdź wspólne przesunięcie tekstu do 1,5 s i korekty granic słów do 0,25 s.</small>
      {adjusted && (corrections.length ? <>
        {proposal && proposal.offset !== 0 && <strong role="status">Przesunięcie tekstu o {Math.round(Math.abs(proposal.offset) * 1000)} ms {proposal.offset > 0 ? "później" : "wcześniej"}.</strong>}
        <label>Zmiany ({corrections.length}) <select aria-label="Propozycje czasów" value={choice}
          onChange={e => setChoice(Number(e.target.value))}>
          {choices}
        </select></label>
        <span>{[words, adjusted].map(list => {
          const w = list[corrections[choice]];
          return `${w.start.toFixed(2)}–${w.end.toFixed(2)} s`;
        }).join(" → ")}</span>
        <button disabled={busy} onClick={() => void run(async () => {
          const w = adjusted[corrections[choice]];
          previewVocal(w.start, w.end, true);
        })}>Odsłuchaj propozycję</button>
        <button disabled={busy} onClick={() => {
          setWords(adjusted); setProposal(null);
          setMessage("Zastosowano propozycje w edytorze. Aby je zachować, wybierz „Zapisz tekst”.");
        }}>Zastosuj czasy słów</button>
        <button onClick={() => setProposal(null)}>Odrzuć propozycje</button>
      </> : <span role="status">Brak pewnych zmian czasu.</span>)}
    </div>}
    {!!words.length && <LineTiming visible={visible} words={words} duration={duration} startVocal={startVocalTiming}
      onApply={(adjusted) => {
        setWords(adjusted);
        setMessage("Zastosowano czasy wersów. Sprawdź tekst i zapisz zmiany.");
      }} />}
    <details>
      <summary>Porównaj z własnym tekstem</summary>
      <label>Tekst referencyjny<textarea value={reference} onChange={(event) => setReference(event.target.value)} placeholder="Wklej tekst, do którego masz prawo." /></label>
      <small>Porównanie jest orientacyjne. Tekst pozostaje w tej karcie i nie jest zapisywany.</small>
      {referenceWords.length > 0 && !comparison && <p>Tekst jest zbyt długi do porównania w przeglądarce.</p>}
      {comparison && comparison.missing.length > 0 && <p>Brak w transkrypcji: {comparison.missing.join(" ")}</p>}
    </details>
    {words.length > 0 && <details open>
      <summary>Popraw słowa i czasy ({words.length})</summary>
      {pages > 1 && <div className="karaoke-actions">
        <button disabled={!currentPage} onClick={() => showPage(currentPage - 1)}>Poprzednie słowa</button>
        <label>Zakres słów <select value={currentPage} onChange={event => showPage(Number(event.target.value))}>
          {Array.from({ length: pages }, (_, i) => <option key={i} value={i}>
            {i * pageSize + 1}–{Math.min((i + 1) * pageSize, words.length)}
          </option>)}
        </select></label>
        <button disabled={currentPage + 1 >= pages} onClick={() => showPage(currentPage + 1)}>Następne słowa</button>
      </div>}
      {selectedIndex !== null && selectedWord && <div className="karaoke-word-timing" aria-label="Korekta czasu słowa">
        <strong>Słowo {selectedIndex + 1}: {selectedWord.text}</strong>
        {timingButtons(selectedIndex, selectedWord, "start")}
        {timingButtons(selectedIndex, selectedWord, "end")}
        <button type="button" onClick={() => listen(selectedIndex)}>Odsłuchaj ponownie</button>
      </div>}
      <WordRows words={words} offset={currentPage * pageSize} different={comparison?.different} edit={edit} listen={listen} />
    </details>}
  </section>;
}
