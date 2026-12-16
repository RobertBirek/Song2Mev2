import { guitarShape, transpose } from "./harmony";

const open: Record<string, (number | null)[]> = {
  Bm7: [null, 2, 0, 2, 0, 2], B7: [null, 2, 1, 2, 0, 2],
  Cmaj7: [null, 3, 2, 0, 0, 0], G7: [3, 2, 0, 0, 0, 1],
  Gmaj7: [3, 2, 0, 0, 0, 2], D7: [null, null, 0, 2, 1, 2],
  Dmaj7: [null, null, 0, 2, 2, 2], Dm7: [null, null, 0, 2, 1, 1],
};

export function easyShape(chord: string) {
  if (open[chord]) return open[chord];
  const shape = guitarShape(chord);
  if (shape.includes(0)) return shape;
  // Keep each chord tone once, dropping doubled notes from the full barré.
  const seventh = chord.endsWith("7");
  if (shape[0] !== null) return shape.map((f, i) => i >= (seventh ? 2 : 3) ? f : null);
  return shape.map((f, i) => i >= (seventh ? 1 : 2) && i <= 4 ? f : null);
}

export function recommend(sounds: string[]) {
  const counts = new Map<string, number>();
  for (const chord of sounds) if (chord) counts.set(chord, (counts.get(chord) ?? 0) + 1);
  let best = 0, minimum = Infinity;
  for (let fret = 0; fret <= 11; fret++) {
    let cost = 0;
    for (const [sound, count] of counts) {
      const shape = easyShape(transpose(sound, -fret));
      const pressed = shape.filter(f => f).length;
      cost += count * (pressed + (shape.includes(0) ? 0 : 6) + fret * 0.15);
    }
    if (cost < minimum) { best = fret; minimum = cost; }
  }
  return best;
}
