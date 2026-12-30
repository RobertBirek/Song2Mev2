import { useEffect, useRef, useState } from "react";
import { AudioLines, Headphones, Square } from "lucide-react";
import { formatTime } from "./Transport";
import "./instrumentVersions.css";

const standard = "sssss";
const sources: Record<string, string> = { s: standard, d: "ddddd", b: "sssbb", c: "ssscc" };
const names: Record<string, string> = { s: "Standard", d: "Demucs 6s", b: "Banquet", c: "Song2Me AI" };
const instruments = ["vocals", "bass", "drums", "guitar", "piano"];
const labels = ["Wokal", "Bas", "Perkusja", "Gitara", "Pianino"];

export type Versions = {
  status?: string; selected: string; engines: string[]; ready: string[];
  fallback?: string[]; code?: string; error?: string; cancel?: number;
  progress?: { phase: "loading" | "separating" | "saving"; percent: number | null;
    elapsed_seconds: number; remaining_seconds: number | null };
};
export const pianoSource = (code = standard) => names[code[4]];
export const versionQuery = (code?: string, prefix = "?") => code ? prefix + "version=" + code : "";

type Props = {
  project: string; info: Versions; loaded: string; disabled: boolean; visible: boolean;
  position: number; duration: number; playing: boolean; pause: () => void;
  request: (url: string, init?: RequestInit) => Promise<Response>;
  submit: (code?: string, apply?: boolean) => void; load: () => void;
};

export function InstrumentVersions({ project, info, loaded, disabled, visible, position, duration, playing,
  pause, request, submit, load }: Props) {
  const [chosen, choose] = useState(info.selected);
  const [instrument, select] = useState(4);
  const [side, switchTo] = useState(0);
  const [match, setMatch] = useState(true);
  const [state, setState] = useState<"idle" | "loading" | "playing" | "error">("idle");
  const player = useRef<{ context: AudioContext; gains: GainNode[]; levels: number[]; abort: AbortController } | null>(null);
  const pending = info.status === "running" || info.status === "queued";
  const busy = pending || disabled;
  const start = Math.max(0, Math.min(position, duration - 12));
  function options(index: number) {
    return ["s", ...Object.keys(sources).filter(k => info.ready.includes(sources[k]) && sources[k][index] === k && !(k === "b" && info.fallback?.includes(instruments[index])))];
  }
  const choices = options(instrument);
  useEffect(() => {
    if (choices.length === 1 && info.ready.length) {
      const next = labels.findIndex((_, i) => options(i).length > 1);
      if (next !== -1) select(next);
      switchTo(0);
    }
    stop();
  }, [info.ready.join(",")]);
  function stop() {
    const current = player.current;
    player.current = null;
    current?.abort.abort();
    void current?.context.close();
    setState("idle");
  }
  useEffect(() => () => stop(), []);
  useEffect(() => { if (!visible || playing || disabled) stop(); }, [visible, playing, disabled]);
  useEffect(() => { choose(info.selected); }, [info.selected]);
  useEffect(() => { if (!playing) stop(); }, [start]);
  function change(index: number) {
    switchTo(index);
    const current = player.current;
    current?.gains.forEach((g, i) => g.gain.setTargetAtTime(i === index ? current.levels[i] : 0, current.context.currentTime, .005));
  }
  async function listen() {
    if (player.current) return stop();
    if (playing) pause();
    const abort = new AbortController();
    try {
      setState("loading");
      const context = new AudioContext({ sampleRate: 44100 });
      const gains = choices.map(() => context.createGain());
      const levels = choices.map(() => 1);
      player.current = { context, gains, levels, abort };
      change(side);
      await context.resume();
      const buffers = await Promise.all(choices.map(async key => {
        const url = "/api/projects/" + project + "/versions/" + sources[key] + "/" + instruments[instrument];
        const response = await request(url + "?start=" + start.toFixed(5), { signal: abort.signal });
        return context.decodeAudioData(await response.arrayBuffer());
      }));
      if (abort.signal.aborted) return;
      if (match) {
        const rms = buffers.map(buffer => {
          let sum = 0;
          for (let channel = 0; channel < buffer.numberOfChannels; channel++) {
            const samples = buffer.getChannelData(channel);
            for (let i = 0; i < samples.length; i++) sum += samples[i] ** 2;
          }
          return Math.sqrt(sum / buffer.length / buffer.numberOfChannels);
        });
        const target = Math.min(...rms.filter(x => x > .001));
        rms.forEach((value, i) => { if (value > .001) levels[i] = target / value; });
        change(side);
      }
      const at = context.currentTime + .08;
      buffers.forEach((buffer, i) => {
        const node = context.createBufferSource();
        node.buffer = buffer;
        node.loop = true;
        node.connect(gains[i]).connect(context.destination);
        node.start(at);
      });
      setState("playing");
    } catch {
      if (!abort.signal.aborted) { stop(); setState("error"); }
    }
  }
  const running = state === "playing" || state === "loading";
  return <details className="instrument-versions" onToggle={e => { if (!e.currentTarget.open) stop(); }}>
    <summary><AudioLines size={18} /> Wersje instrumentów
      <small>{pending ? "W trakcie" : loaded === standard ? "Standard" : "Własny wybór"}</small>
    </summary>
    <div className="version-body">
      <div className="version-row">
        {info.engines.filter(code => !info.ready.includes(code)).map(code =>
          <button key={code} disabled={busy} onClick={() => submit(code)}>
            {code === sources.d ? "Dokładny · Demucs 6s z oryginału" : "Pianino i gitara · " + names[code[4]]}
          </button>)}
      </div>
      {!info.ready.length && <p>Przygotuj drugą wersję z oryginału. W czasie analizy możesz korzystać z obecnego miksu.</p>}
      {info.engines.includes(sources.b) && !info.ready.includes(sources.b) &&
        <p>Banquet korzysta z brzmienia wydzielonej gitary i pianina jako wzorca. Analiza może zająć kilkadziesiąt minut.</p>}
      {pending && <div className="version-row" role="status">
        <span>{info.cancel ? "Anulowanie…" : info.status === "queued" ? "W kolejce" : "Przygotowywanie wersji"}
          {info.progress?.percent != null && " · " + info.progress.percent + "%"}</span>
        <progress aria-label="Postęp wersji instrumentów" max={100} value={info.progress?.percent ?? undefined}/>
        <button disabled={disabled || !!info.cancel} onClick={() => submit()}>Anuluj analizę</button>
      </div>}
      {info.fallback?.length ? <p>Za cichy wzorzec dla Banquet. Zachowano standard dla ścieżki {info.fallback.map(i => labels[instruments.indexOf(i)]).join(", ")}.</p> : null}
      {info.error && <p role="alert">{info.error}</p>}
      {info.ready.length > 0 && <>
        <div className="version-audition">
          <div className="version-row"><strong>Porównaj w pętli</strong>
            <select aria-label="Porównywany instrument" value={instrument} onChange={event => {
              stop(); select(Number(event.target.value)); switchTo(0);
            }}>{labels.map((label, i) => options(i).length > 1 && <option key={i} value={i}>{label}</option>)}</select>
            <span>{formatTime(start)} – {formatTime(Math.min(duration, start + 12))}</span>
          </div>
          <div className="version-row">
            <button disabled={disabled} onClick={() => void listen()}>
              {running ? <Square size={15}/> : <Headphones size={15}/>}
              {state === "loading" ? "Przerwij" : running ? "Zatrzymaj odsłuch" : "Odsłuchaj"}</button>
            {choices.map((key, i) => <button key={key} disabled={state === "loading"} aria-pressed={i === side} onClick={() => change(i)}>
              {"ABCD"[i]} · {names[key]}</button>)}
          </div>
          <div className="version-row">
            <label><input type="checkbox" checked={match} disabled={running}
              onChange={event => setMatch(event.target.checked)}/> Wyrównaj głośność próbek</label>
            <button disabled={busy || !choices[side] || chosen[instrument] === choices[side]}
              onClick={() => choose(chosen.slice(0, instrument) + choices[side] + chosen.slice(instrument + 1))}>
              Wybierz wersję {"ABCD"[side]}
            </button>
          </div>
          {state === "error" && <p role="alert">Nie udało się odtworzyć próbek.</p>}
          <small>Przesuń kursor w mikserze, aby zmienić fragment. Przełączaj wersje podczas odsłuchu.</small>
        </div>
        <div className="version-grid">
          {labels.map((name, i) => <label key={name}>{name}
            <select value={chosen[i]} disabled={busy || options(i).length === 1} onChange={e =>
              choose(chosen.slice(0, i) + e.target.value + chosen.slice(i + 1))}>
              {options(i).map(key => <option key={key} value={key}>{names[key]}</option>)}
            </select></label>)}
        </div>
        {loaded !== info.selected && <p role="status">Wybrane ścieżki są gotowe. Mikser nadal odtwarza poprzednią wersję.</p>}
        <p>„Pozostałe” uzupełnią miks. Po wczytaniu możesz ponownie wygenerować nuty w sekcji Nuty → Pianino.</p>
        <div className="version-row">
          {loaded !== info.selected && <button className="primary" disabled={disabled} onClick={load}>Wczytaj wybrane ścieżki</button>}
          <button disabled={busy || chosen === info.selected} className="primary" onClick={() => submit(chosen, true)}>Zastosuj wybór</button>
          <button disabled={busy || (info.selected === standard && chosen === standard)} onClick={() => {
            choose(standard); if (info.selected !== standard) submit(standard, true);
          }}>Przywróć standard</button>
        </div>
      </>}
    </div>
  </details>;
}
