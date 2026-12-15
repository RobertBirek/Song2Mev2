import { memo, useEffect, useRef } from "react";
import type { Player } from "./audio";

export const StereoMeter = memo(function StereoMeter({ player, playing }: { player: Player; playing: boolean }) {
  const container = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const meters = container.current!.querySelectorAll<HTMLElement>("[role=meter]");
    const holdUntil = [0, 0];
    function draw() {
      const now = performance.now();
      meters.forEach((meter, channel) => {
        const db = playing ? player.peakDb(channel) : -60;
        if (db > 0) holdUntil[channel] = now + 1000;
        meter.setAttribute("aria-valuenow", String(Math.min(0, Math.round(db))));
        meter.setAttribute("aria-valuetext", db <= -60 ? "Cisza" : `${db.toFixed(1)} dBFS`);
        meter.style.setProperty("--level", `${Math.min(100, (db + 60) * 100 / 60)}%`);
        meter.classList.toggle("overload", now < holdUntil[channel]);
      });
    }
    draw();
    if (!playing) return;
    const timer = window.setInterval(draw, 50);
    return () => window.clearInterval(timer);
  }, [player, playing]);

  return <div ref={container} className="stereo-meter" title="Poziom szczytowy od −60 do 0 dBFS. Czerwone pole oznacza przekroczenie 0 dBFS.">
    {["L", "P"].map((side, i) => <div key={side} role="meter" aria-label={`Poziom: ${i ? "prawy" : "lewy"} kanał`}
      aria-valuemin={-60} aria-valuemax={0} aria-valuenow={-60}>{side}<span /></div>)}
  </div>;
});
