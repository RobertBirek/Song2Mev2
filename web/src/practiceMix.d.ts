import type { Practice } from "./practiceScore";

export const sampleRate: number;
export function cycle(
  bars: Practice["bars"],
  beats: number,
  end: number,
  first: number,
  last: number,
): {
  from: number;
  to: number;
  period: number;
  beats: number;
  lead: number;
  frames: number;
};
export function mix(
  out: Float32Array,
  offset: number,
  part: number,
  span: ReturnType<typeof cycle>,
  voices: Practice["voices"],
  samples: Record<string, Float32Array>,
): void;
