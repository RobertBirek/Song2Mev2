import type { Section } from "./sections";

export function songSequence(parts: Section[], duration: number): Section[] {
  return [...parts].sort((a, b) => a.start - b.start)
    .concat({ name: "Cały utwór", start: 0, end: duration });
}
