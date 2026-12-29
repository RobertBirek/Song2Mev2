import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ArrowRight, Eye, EyeOff, LogOut, Monitor, ShieldCheck, Smartphone, WifiOff, X } from "lucide-react";
import "./session.css";

const endpoint = "/api/auth/";
const sessionEvent = "song2me-session";
const mutation = { "X-Song2Me-Request": "1" };
const initial = document.querySelector<HTMLMetaElement>('meta[name="song2me-session"]')?.content;
const tabs = initial && typeof BroadcastChannel !== "undefined" ? new BroadcastChannel(sessionEvent) : null;

function signal(action: "logout" | "login" | "check") {
  window.dispatchEvent(new CustomEvent(sessionEvent, { detail: action }));
  if (action !== "check") tabs?.postMessage(action);
}

export async function apiFetch(url: string, options?: RequestInit) {
  const response = await fetch(url, options);
  if (response.status === 401) signal("check");
  return response;
}

// The open editor stays mounted behind a modal if its session expires. Never
// replay a mutation automatically, since it may have already been committed.
export function SessionGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<"login" | "active" | "locked">(initial === "login" ? "login" : "active");
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    if (!initial) return;
    let revision = 0;
    async function check() {
      const seq = ++revision;
      try {
        const response = await fetch(endpoint + "session");
        if (seq !== revision) return;
        if (response.status === 401) {
          setState((s) => (s === "active" ? "locked" : s));
        } else if (response.ok) setState("active");
      } catch {
        /* Network loss alone does not end a session. */
      }
    }
    function receive(action: string) {
      revision++;
      if (action === "logout") setState("login");
      else void check();
    }
    const local = (event: Event) => {
      const action = (event as CustomEvent).detail;
      if (action === "login") {
        revision++;
        setState("active");
      } else receive(action);
    };
    const remote = (event: MessageEvent) => receive(event.data);
    const visible = () => {
      if (!document.hidden) void check();
    };
    const restored = (event: PageTransitionEvent) => {
      if (event.persisted) void check();
    };
    window.addEventListener(sessionEvent, local);
    tabs?.addEventListener("message", remote);
    document.addEventListener("visibilitychange", visible);
    window.addEventListener("pageshow", restored);
    // A cross-site navigation can omit the Strict cookie on the first request.
    if (initial === "login") void check();
    const timer = window.setInterval(visible, 30000);
    return () => {
      revision++;
      clearInterval(timer);
      window.removeEventListener(sessionEvent, local);
      tabs?.removeEventListener("message", remote);
      document.removeEventListener("visibilitychange", visible);
      window.removeEventListener("pageshow", restored);
    };
  }, []);
  useLayoutEffect(() => {
    if (state === "locked") {
      dialog.current?.showModal();
      window.dispatchEvent(new Event("song2me-lock"));
    }
  }, [state]);
  if (state === "login") return <Login />;
  return (
    <>
      {children}
      {state === "locked" && (
        <dialog
          ref={dialog}
          className="session-lock"
          aria-label="Sesja wygasła"
          onCancel={(e) => e.preventDefault()}
        >
          <Login resume />
        </dialog>
      )}
    </>
  );
}

function Wave() {
  return (
    <svg className="session-wave" aria-hidden="true" viewBox="0 0 1440 500" preserveAspectRatio="none">
      <defs>
        <linearGradient id="wave-ink">
          <stop stopColor="#70d1bd" />
          <stop offset=".34" stopColor="#aab8f8" stopOpacity="0" />
          <stop offset=".66" stopColor="#70d1bd" stopOpacity="0" />
          <stop offset="1" stopColor="#aab8f8" />
        </linearGradient>
      </defs>
      {Array.from({ length: 32 }, (_, i) => (
        <path
          key={i}
          stroke="url(#wave-ink)"
          fill="none"
          strokeWidth="1.35"
          d={`M-20 ${290 - i * 4} C 120 ${90 + i * 13}, 155 ${580 - i * 6}, 280 250 S450 ${210 + i * 4},720 250 S1010 ${380 - i * 6},1130 250 S1280 ${-100 + i * 9},1460 ${390 - i * 6}`}
        />
      ))}
    </svg>
  );
}

function Login({ resume = false }: { resume?: boolean }) {
  const [show, reveal] = useState(false),
    [busy, wait] = useState(false),
    [error, tell] = useState("");
  const input = useRef<HTMLInputElement>(null);
  return (
    <main className="sign-in">
      <Wave />
      <form
        method="post"
        onSubmit={async (e) => {
          e.preventDefault();
          if (busy) return;
          const data = new FormData(e.currentTarget);
          wait(true);
          tell("");
          try {
            const r = await fetch(endpoint + "login", {
              method: "POST",
              headers: { ...mutation, "Content-Type": "application/json" },
              body: JSON.stringify({ password: data.get("password"), remember: data.has("remember") }),
            });
            if (r.status === 429)
              tell(`Zbyt wiele prób. Spróbuj ponownie za ${r.headers.get("Retry-After") ?? 60} s.`);
            else if (r.status === 401) {
              tell("Nieprawidłowe hasło. Spróbuj ponownie.");
              input.current?.select();
            } else if (!r.ok) tell("Nie udało się zalogować. Spróbuj ponownie.");
            else if (!(await fetch(endpoint + "session")).ok)
              tell("Sprawdź, czy przeglądarka zezwala na pliki cookie.");
            else signal("login");
          } catch {
            tell("Brak połączenia ze studiem. Sprawdź sieć.");
          } finally {
            wait(false);
          }
        }}
      >
        <h1>
          <span aria-hidden="true">∿</span>song<b>2</b>me
        </h1>
        <p>{resume ? "Sesja wygasła. Zaloguj się, żeby wrócić do pracy." : "Twoje studio ćwiczeń"}</p>
        <label htmlFor="access">Hasło</label>
        <div className="session-password">
          <input
            ref={input}
            id="access"
            name="password"
            autoComplete="current-password"
            type={show ? "text" : "password"}
            required
          />
          <button type="button" aria-label={show ? "Ukryj hasło" : "Pokaż hasło"} onClick={() => reveal(!show)}>
            {show ? <EyeOff /> : <Eye />}
          </button>
        </div>
        <label className="session-remember">
          <input type="checkbox" name="remember" />
          Zapamiętaj mnie na 90 dni
        </label>
        {error && <p role="alert">{error}</p>}
        <button className="primary" type="submit" disabled={busy}>
          {busy ? "Logowanie…" : "Zaloguj się"}
          <ArrowRight size={19} />
        </button>
        <a href="/offline.html" target={resume ? "_blank" : undefined} rel="noopener">
          <WifiOff size={17} />
          Ćwiczenia offline
        </a>
      </form>
    </main>
  );
}

type Device = { id: string; agent: string; last_seen: number; expires: number; current: boolean };
function deviceName(agent: string) {
  const browser = /Edg/.test(agent)
    ? "Edge"
    : /Firefox|FxiOS/.test(agent)
      ? "Firefox"
      : /OPR/.test(agent)
        ? "Opera"
        : /Chrome|CriOS/.test(agent)
          ? "Chrome"
          : /Safari/.test(agent)
            ? "Safari"
            : "Przeglądarka";
  const system = /Android/.test(agent)
    ? "Android"
    : /iPhone|iPad/.test(agent)
      ? "iOS"
      : /Windows/.test(agent)
        ? "Windows"
        : /Macintosh/.test(agent)
          ? "macOS"
          : /Linux/.test(agent)
            ? "Linux"
            : "Inny system";
  return browser + " · " + system;
}

export function SessionMenu() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [devices, set] = useState<Device[]>([]),
    [error, tell] = useState(""),
    [busy, wait] = useState(false);
  async function manage(action: "list" | "logout" | "all" | "revoke", id?: string) {
    if (busy) return;
    if (
      action !== "list" &&
      !confirm(
        action === "revoke"
          ? "Wylogować wybrane urządzenie?"
          : (action === "all" ? "Wylogować wszystkie urządzenia?" : "Wylogować się z Song2Me?") +
              " Zapisz wcześniej zmiany. Miksy offline pozostaną dostępne.",
      )
    )
      return;
    wait(true);
    tell("");
    try {
      if (action !== "list") {
        const url = action === "logout" ? "logout" : action === "all" ? "sessions" : "sessions/" + id;
        const response = await apiFetch(endpoint + url, {
          method: action === "logout" ? "POST" : "DELETE",
          headers: mutation,
        });
        if (!response.ok) throw Error();
        if (action !== "revoke") {
          signal("logout");
          return;
        }
      }
      const result = await apiFetch(endpoint + "sessions");
      if (!result.ok) throw Error();
      set(await result.json());
    } catch {
      tell("Nie udało się potwierdzić operacji. Sprawdź połączenie i spróbuj ponownie.");
    } finally {
      wait(false);
    }
  }
  return (
    <>
      <div className="session-menu">
        <button
          disabled={busy}
          onClick={() => {
            set([]);
            dialog.current?.showModal();
            void manage("list");
          }}
          aria-label="Bezpieczeństwo"
          title="Bezpieczeństwo"
        >
          <ShieldCheck />
          <span>Bezpieczeństwo</span>
        </button>
        <button disabled={busy} aria-label="Wyloguj" title="Wyloguj" onClick={() => manage("logout")}>
          <LogOut />
          <span>Wyloguj</span>
        </button>
      </div>
      {error && !dialog.current?.open && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <dialog className="devices" ref={dialog} aria-labelledby="devices-heading" onClose={() => tell("")}>
        <header>
          <h2 id="devices-heading">Bezpieczeństwo</h2>
          <button aria-label="Zamknij zabezpieczenia" onClick={() => dialog.current?.close()}>
            <X size={20} />
          </button>
        </header>
        <p>Aktywne sesje Song2Me</p>
        {busy && <p role="status">Aktualizuję listę…</p>}
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        {devices.map((d) => (
          <div key={d.id} className="device">
            {/Mobile|Android|iPad/.test(d.agent) ? <Smartphone /> : <Monitor />}
            <div>
              <strong>{deviceName(d.agent)}</strong>
              {d.current && <b>To urządzenie</b>}
              <small>Ostatnia aktywność · {new Date(d.last_seen * 1000).toLocaleString("pl-PL")}</small>
              <small>Sesja do {new Date(d.expires * 1000).toLocaleString("pl-PL")}</small>
            </div>
            <button disabled={busy} onClick={() => manage(d.current ? "logout" : "revoke", d.id)}>
              Wyloguj
            </button>
          </div>
        ))}
        <p>Wylogowanie zachowa zapisane miksy offline na urządzeniu.</p>
        <button disabled={busy} onClick={() => manage("all")}>
          Wyloguj ze wszystkich urządzeń
        </button>
      </dialog>
    </>
  );
}
