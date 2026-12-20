import { useEffect, useRef } from "react";

type Props = { buffer: AudioBuffer; color: string };

export function Waveform({ buffer, color }: Props) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    let drawnWidth = 0, drawnHeight = 0, drawnRatio = 0;
    const draw = () => {
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      const ratio = window.devicePixelRatio || 1;
      // Display:none reports zero, but keeps the canvas bitmap for the next visit.
      if (!width || !height || (width === drawnWidth && height === drawnHeight && ratio === drawnRatio)) return;
      canvas.width = width * ratio;
      canvas.height = height * ratio;
      const context = canvas.getContext("2d");
      if (!context) return;
      context.scale(ratio, ratio);
      context.strokeStyle = color;
      context.globalAlpha = 0.85;
      const data = buffer.getChannelData(0);
      const step = Math.max(1, Math.ceil(data.length / width));
      context.beginPath();
      for (let x = 0; x < width; x += 2) {
        let peak = 0;
        const start = x * step;
        for (let index = start; index < Math.min(start + step * 2, data.length); index++) {
          peak = Math.max(peak, Math.abs(data[index]));
        }
        const amplitude = Math.max(1, peak * height * 0.46);
        context.moveTo(x + 0.5, height / 2 - amplitude);
        context.lineTo(x + 0.5, height / 2 + amplitude);
      }
      context.stroke();
      drawnWidth = width;
      drawnHeight = height;
      drawnRatio = ratio;
    };
    const observer = new ResizeObserver(draw);
    observer.observe(canvas);
    draw();
    return () => observer.disconnect();
  }, [buffer, color]);
  return <canvas className="waveform" ref={ref} aria-hidden="true" />;
}
