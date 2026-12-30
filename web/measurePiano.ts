// Synthetic events only. No project data or model download in CI.
import { arrange, grid, quantize, type Attack, type Detection, type Timing } from "./src/piano";
import { engrave, pianoMidi } from "./src/pianoNotation";
import { Midi } from "@tonejs/midi";
import assert from "node:assert/strict";

const timing: Timing = {
  start: 0,
  end: 8,
  bpm: 120,
  beats: 4,
  anchor: 0,
  division: 4,
  changes: [{ at: 4, bpm: 90 }],
};
const attack = (time: number, pitch: number, duration = 0.5, confidence = 0.9): Attack => ({
  time,
  pitch,
  duration,
  velocity: 85,
  confidence,
});
const source: Detection = {
  engine: "crnn",
  notes: [
    ...[36, 48, 55, 60, 64, 67, 72, 76, 88].map((p) => attack(0, p, 1.3)),
    attack(0.14, 90),
    attack(0.16, 90),
    attack(0.56, 56, 0.8, 0.33),
    attack(1.5, 54),
    attack(1.5 + 1 / 6, 55),
    attack(1.5 + 2 / 6, 57),
    attack(3.75, 60, 1),
    attack(4.05, 64, 0.1),
    attack(6.7, 62),
  ],
  pedals: [{ time: 3.85, end: 4.7 }],
};

async function test() {
  for (const variant of ["faithful", "medium", "easy"] as const) {
    const s = arrange(source, timing, variant);
    if (variant === "faithful") {
      assert.equal(s.notes.length, source.notes.length);
      assert.ok(s.flags.some((f) => f.reason === "span"));
      assert.ok(s.flags.some((f) => f.reason === "weak"));
    } else {
      assert.ok(s.flags.some((f) => f.reason === "removed"));
      for (const e of quantize(s, s.notes, s.written)) {
        assert.ok(Math.abs(e.time - e.n.time) < 1e-6);
        assert.ok(Math.abs(e.end - e.n.time - e.n.duration) < 1e-6);
      }
      for (const n of s.notes) {
        const active = s.notes.filter(
          (p) => p.hand === n.hand && p.time <= n.time && p.time + p.duration > n.time + 0.000001,
        );
        const pitches = active.map((p) => p.pitch);
        assert.ok(active.length <= (variant === "medium" ? 5 : 2));
        assert.ok(Math.max(...pitches) - Math.min(...pitches) <= (variant === "medium" ? 12 : 10));
      }
    }
    for (const hand of [0, 1, 2]) {
      const { xml } = engrave(s, hand);
      const notes = s.notes.filter((n) => !hand || n.hand === hand);
      assert.equal(
        (xml.match(/<pitch>/g) || []).length - (xml.match(/<tie type="stop"/g) || []).length,
        notes.length,
      );
      const midi = new Midi(await (await pianoMidi(s, hand)).arrayBuffer());
      if (!hand) assert.deepEqual(midi.tracks.map((t) => t.channel), [0, 1]);
      const exported = midi.tracks.flatMap((t) => t.notes);
      assert.equal(exported.length, notes.length);
      assert.ok(notes.every((n) => exported.some((m) => m.midi === n.pitch && Math.abs(m.time - n.time) < 0.002)));
      assert.equal(midi.header.tempos.length, 2);
      assert.equal((xml.match(/<tie type="stop"/g) || []).length, (xml.match(/<tie type="start"/g) || []).length);
      if (!hand && variant === "faithful") {
        assert.ok(xml.includes("<beam "));
        assert.ok(xml.includes("<time-modification>"));
        assert.ok(xml.includes("<pedal "));
      }
    }
  }
  const { seconds, tick } = grid(timing);
  assert.ok(Math.abs(seconds(tick(6.125)) - 6.125) < 1e-8);
  console.log("Pianino · 3 poziomy, powtórzenia, trzymane dźwięki, takt i obie ręce OK");
}
void test();
