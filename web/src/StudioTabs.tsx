import { useLayoutEffect, useRef } from "react";
import { AudioLines, BookOpenText, Download, Guitar, Metronome } from "lucide-react";

const tools = [
  ["Miks", AudioLines],
  ["Próba", Metronome],
  ["Tekst", BookOpenText],
  ["Nuty", Guitar],
  ["Eksport", Download],
] as const;
export type StudioTab = typeof tools[number][0];
export const tabId = (tab: StudioTab) => `studio-${tab}`;

export function StudioTabs({ tab, select }: { tab: StudioTab; select: (next: StudioTab) => void }) {
  const bar = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    bar.current?.querySelector("[aria-selected=true]")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [tab]);
  return <div ref={bar} className="studio-tabs" role="tablist" aria-label="Narzędzia utworu">
    {tools.map(([name, Icon], i) => <button key={name} type="button" role="tab" id={tabId(name)}
      aria-controls="studio-tools" aria-selected={tab === name} tabIndex={tab === name ? 0 : -1}
      onClick={() => select(name)}
      onKeyDown={event => {
        const index = event.key === "Home" ? 0 : event.key === "End" ? tools.length - 1
          : event.key === "ArrowRight" ? (i + 1) % tools.length
          : event.key === "ArrowLeft" ? (i + tools.length - 1) % tools.length : -1;
        if (index < 0) return;
        event.preventDefault();
        document.getElementById(tabId(tools[index][0]))?.focus();
      }}>
      <Icon aria-hidden="true" size={18} />{name}
    </button>)}
  </div>;
}
