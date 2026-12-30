// Included after practiceMix.js in the same standalone module, both for the
// sandboxed practice view and a downloaded file. No network or storage access.
const by = (id) => document.getElementById(id);
const data = JSON.parse(by("data").textContent);
by("data").remove();
const { bars, beats, voices, end, samples, marks, title, version } = data;
const modes = [...document.querySelectorAll("[data-mode]")];
const sheet = document.querySelector(".sheet");
const dots = Array.from({ length: beats }, () => by("dots").appendChild(document.createElement("i")));
const first = bars[0].number,
  last = bars.at(-1).number;
let startBar = 0,
  endBar = bars.length - 1;
document.title = title + " · Song2Me";
document.querySelector("h1").textContent = title;
document.querySelector(".artist").textContent = version;
document.querySelector(".meta b").textContent =
  first === last ? "Takt " + first : "Takty " + first + "–" + last;
document.querySelector(".meta span").textContent = +bars[0].bpm.toFixed(2) + " BPM · " + beats + "/4";
const format = (t) => Math.floor(t / 60) + ":" + String(Math.floor(t % 60)).padStart(2, "0");

// The only markup here is Verovio output from the numeric notation writer.
// Keep IDs unique across the two page layouts, including SVG references.
function install(id, pages, prefix) {
  const root = by(id);
  root.innerHTML = pages
    .map((svg) =>
      svg.replace(
        /(\bid="|xlink:href="#|href="#|url\(#|#)([a-zA-Z][\w-]*)/g,
        (_, attr, name) => attr + prefix + name,
      ),
    )
    .join("");
}
install("desktop", data.pages, "w");
install("mobile", data.mobile, "m");
if (!data.mobile.length) by("desktop").classList.add("long");
data.pages = data.mobile = null;

function nodes(id) {
  return [by("w" + id), by("m" + id)].filter(Boolean);
}
for (const m of marks) m.nodes = nodes(m.id);
for (const [i, bar] of bars.entries()) {
  bar.nodes = nodes("bar" + bar.number);
  for (const g of bar.nodes) {
    const paths = [...g.querySelectorAll(".staff > path")].map((p) =>
      p
        .getAttribute("d")
        .match(/-?\d+(?:\.\d+)?/g)
        .map(Number),
    );
    if (paths.length) {
      const top = Math.min(...paths.map((p) => p[1])),
        bottom = Math.max(...paths.map((p) => p[1]));
      const box = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      const attrs = {
        x: paths[0][0] + 12,
        y: top - 300,
        width: paths[0][2] - paths[0][0] - 24,
        height: bottom - top + 600,
        class: "area",
      };
      for (const key in attrs) box.setAttribute(key, attrs[key]);
      g.prepend(box);
    }
    g.onclick = () => jump(i);
  }
}
const keys = new Map(),
  names = ["C", "Des", "D", "Es", "E", "F", "Ges", "G", "As", "A", "B", "H"];
const black = (p) => [1, 3, 6, 8, 10].includes(p % 12);
const right = voices.filter((n) => n.hand === 1);
let low = Math.max(21, Math.min(60, ...right.map((n) => n.pitch)) - 1);
let high = Math.min(108, Math.max(72, ...right.map((n) => n.pitch)) + 1);
if (black(low)) low--;
if (black(high)) high++;
let whites = 0;
for (let p = low; p <= high; p++) if (!black(p)) whites++;
let index = 0;
for (let p = low; p <= high; p++) {
  const key = by("keyboard").appendChild(document.createElement("span"));
  key.className = black(p) ? "key black" : "key";
  key.style.left = ((black(p) ? index - 0.31 : index++) * 100) / whites + "%";
  key.style.width = ((black(p) ? 0.62 : 1) * 100) / whites + "%";
  keys.set(p, key);
}
let span = cycle(bars, beats, end, startBar, endBar);
let mode = "auto",
  ctx,
  output,
  base = 0,
  position = 0,
  scheduled = 0,
  interval,
  raf,
  starting = false;
const elapsed = () =>
  output ? Math.max(position, Math.floor((ctx.currentTime - base) * sampleRate)) : position;
const decoded = {};
async function decode() {
  const decoder = new OfflineAudioContext(1, 1, sampleRate);
  const pending = Object.keys(samples).filter((name) => !decoded[name]);
  await Promise.all(
    Array.from({ length: 4 }, async () => {
      while (pending.length) {
        const name = pending.pop();
        const bytes = Uint8Array.from(atob(samples[name]), (c) => c.charCodeAt(0));
        decoded[name] = (await decoder.decodeAudioData(bytes.buffer)).getChannelData(0);
      }
    }),
  );
}
function part(lap) {
  return mode === "auto" ? (lap === 0 ? 0 : 2) : { obie: 0, prawa: 1, lewa: 2 }[mode];
}
// Queue short blocks against the audio clock. Memory usage is independent
// of song duration. A timer stalled in a background tab never queues a backlog.
function schedule() {
  const now = elapsed();
  if (scheduled < now) scheduled = now;
  while (scheduled < now + sampleRate * 2) {
    const offset = scheduled % span.frames;
    const frames = Math.min(span.frames - offset, sampleRate);
    const buffer = ctx.createBuffer(1, frames, sampleRate);
    const hand = part(Math.floor(scheduled / span.frames));
    mix(buffer.getChannelData(0), offset, hand, span, voices, decoded);
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(output);
    source.start(base + scheduled / sampleRate);
    scheduled += frames;
  }
}
let previousBar,
  lastStage = "",
  highlighted = [];
function follow(target = previousBar) {
  const el = target?.nodes.find((e) => e.getBoundingClientRect().width);
  if (!el) return;
  const view = sheet.getBoundingClientRect(),
    box = el.getBoundingClientRect();
  if (box.top < view.top || box.bottom > view.bottom) sheet.scrollTop += box.top - view.top - 12;
  if (box.left < view.left || box.right > view.right) sheet.scrollLeft += box.left - view.left - 10;
}
function display(force = false) {
  const t = elapsed(),
    lap = Math.floor(t / span.frames),
    at = t % span.frames;
  const time = span.from + (at - span.lead) / sampleRate;
  const counting = at < span.lead;
  const bar = bars.findLast((b) => b.start <= time + 1e-7);
  const stage = mode === "auto" ? (lap ? "practice" : "show") : mode;
  if (stage !== lastStage) {
    by("message").textContent = {
      show: "Posłuchaj obu rąk. Po pokazie zagraj prawą.",
      practice: "Zagraj prawą ręką. W pętli słyszysz lewą.",
      lewa: "Słyszysz lewą rękę. Zagraj prawą.",
      prawa: "Słyszysz prawą rękę. Powtórz jej partię.",
      obie: "Słyszysz obie ręce. Porównaj swoją grę.",
    }[stage];
    lastStage = stage;
  }
  const current = counting ? undefined : bar;
  if (current !== previousBar || force) {
    previousBar?.nodes.forEach((n) => n.classList.remove("lit"));
    previousBar = current;
    current?.nodes.forEach((n) => n.classList.add("lit"));
    by("bar").textContent = current ? "Takt " + current.number + " / " + last : "Odliczanie";
    if (current) follow();
    else if (startBar) follow(bars[startBar]);
    else {
      sheet.scrollTop = 0;
      sheet.scrollLeft = 0;
    }
  }
  const pulse = counting
    ? Math.floor(at / sampleRate / span.period)
    : bar.beats.findLastIndex((b) => b <= time + 1e-7);
  dots.forEach((dot, i) => dot.classList.toggle("on", i === pulse));
  const active = marks.filter((m) => !counting && m.a <= time && time < m.b);
  for (const m of highlighted)
    if (!active.includes(m)) m.nodes.forEach((n) => n.classList.remove("right", "left"));
  for (const m of active)
    if (!highlighted.includes(m)) m.nodes.forEach((n) => n.classList.add(m.hand === 1 ? "right" : "left"));
  highlighted = active;
  const pitches = new Set();
  const now = counting ? span.from : time;
  for (const n of right) if (n.time <= now + 1e-7 && now < n.end) pitches.add(n.pitch);
  for (const [p, key] of keys) {
    const lit = pitches.has(p);
    key.classList.toggle("lit", lit);
    const label =
      lit && whites < 25
        ? names[p % 12] + Math.floor(p / 12 - 1)
        : p % 12 === 0
          ? "C" + Math.floor(p / 12 - 1)
          : "";
    if (key.textContent !== label) key.textContent = label;
  }
  by("keyText").textContent = counting
    ? "Przygotuj prawą rękę"
    : pitches.size
      ? "Podświetlone klawisze"
      : "Pauza";
  by("position").value = at / sampleRate;
  by("time").textContent = format(at / sampleRate);
}
function redraw() {
  display();
  if (output) raf = requestAnimationFrame(redraw);
}
function status() {
  by("play").disabled = starting;
  by("label").textContent = starting ? "Ładowanie…" : output ? "Pauza" : position ? "Wznów" : "Zacznij";
  by("icon").setAttribute("d", output ? "M5 4H10V20H5ZM14 4H19V20H14Z" : "M6 3L21 12L6 21Z");
}
function pause() {
  if (!output) return;
  position = elapsed();
  output.disconnect();
  output = null;
  clearInterval(interval);
  cancelAnimationFrame(raf);
  status();
  display();
}
function begin() {
  scheduled = position;
  output = ctx.createGain();
  output.connect(ctx.destination);
  base = ctx.currentTime + 0.05 - position / sampleRate;
  schedule();
  interval = setInterval(schedule, 300);
  status();
  display(true);
  redraw();
}
async function toggle() {
  if (starting) return;
  if (output) {
    pause();
    return;
  }
  try {
    starting = true;
    status();
    by("failure").hidden = true;
    ctx ??= new AudioContext();
    await ctx.resume();
    await decode();
    begin();
  } catch {
    pause();
    by("failure").hidden = false;
  } finally {
    starting = false;
    status();
  }
}
function move(frame) {
  const run = !!output;
  pause();
  position = frame;
  if (run) begin();
  else {
    display(true);
    status();
  }
}
function seek(frame) {
  move(Math.floor(elapsed() / span.frames) * span.frames + Math.min(span.frames - 1, Math.max(0, frame)));
}
function jump(i) {
  if (i < startBar || i > endBar) selectRange(0, bars.length - 1);
  seek(span.lead + Math.round((bars[i].start - span.from) * sampleRate));
}
function selectRange(a, b) {
  startBar = a;
  endBar = b;
  span = cycle(bars, beats, end, a, b);
  by("position").max = span.frames / sampleRate;
  by("length").textContent = format(Math.round(span.frames / sampleRate));
  by("startBar").value = first + a;
  by("endBar").value = first + b;
  move(0);
}
if (parent === window && bars.length > 1) {
  by("subrange").hidden = false;
  for (const id of ["startBar", "endBar"]) {
    by(id).min = first;
    by(id).max = last;
  }
  by("loop").onclick = () => {
    const value = (id) => Math.min(last, Math.max(first, Math.floor(+by(id).value))) - first;
    const a = value("startBar");
    selectRange(a, Math.max(a, value("endBar")));
    if (!output) toggle();
  };
  by("reset").onclick = () => selectRange(0, bars.length - 1);
}
selectRange(0, bars.length - 1);
by("position").oninput = (e) => seek(Math.round(+e.target.value * sampleRate));
by("play").onclick = toggle;
by("home").onclick = () => move(0);
for (const button of modes)
  button.onclick = () => {
    const next = button.dataset.mode;
    if (next === mode) return;
    mode = next;
    modes.forEach((b) => b.setAttribute("aria-pressed", String(b === button)));
    move(mode === "auto" ? 0 : elapsed() % span.frames);
  };
window.addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.altKey || e.metaKey || e.target.closest?.("input,a")) return;
  if (e.code === "Space" && !e.target.closest?.("button:not(#play)")) {
    e.preventDefault();
    if (!e.repeat) toggle();
  }
  if (e.code === "Escape" && parent !== window) parent.postMessage("close-piano-practice", "*");
});
window.addEventListener("resize", () => follow());
window.addEventListener("pagehide", () => {
  pause();
  ctx?.close();
});
