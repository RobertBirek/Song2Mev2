import { readFileSync } from "node:fs";
import { strict as assert } from "node:assert";
import { alignVocals } from "./src/musicTiming";

const rate = 8000, duration = 24;
const starts = [2, 4.13, 7.61, 10.1, 13.42, 17.05, 19.38];
const words = starts.flatMap((start, line) => [
  { start, end: start + .4, text: "La", line },
  { start: start + .4, end: start + .85, text: "la", line },
]);

function audio(events: number[], length = .85) {
  const pcm = new Float32Array(rate * duration);
  for (const start of events) {
    for (let i = Math.round(start * rate); i < Math.round((start + length) * rate); i++) {
      pcm[i] = .25 * Math.sin(i * 2 * Math.PI * 200 / rate);
    }
  }
  return { duration, sampleRate: rate, numberOfChannels: 1, getChannelData: () => pcm } as AudioBuffer;
}

for (const delay of [-1.4, -.6, 0, .35, .9, 1.5]) {
  const signal = audio(starts.map((t, i) => t + delay + (i % 3 - 1) * .02));
  const result = alignVocals(signal, words);
  assert.ok(Math.abs(result.offset - delay) < .03);
  for (const [i, w] of result.adjusted.entries()) {
    assert.ok(Math.abs(w.start - words[i].start - delay) < .03);
    assert.ok(Math.abs(w.end - words[i].end - delay) < .03);
    assert.ok(w.start < w.end && (!i || result.adjusted[i - 1].end <= w.start));
  }
  console.log({ delay, detected: result.offset, words: words.length });
}

// Repeated, equally plausible echoes must not shift the whole text.
assert.equal(alignVocals(audio(starts.flatMap(t => [t - .55, t + .55]), .3), words).offset, 0);
assert.equal(alignVocals(audio(starts.slice(0, 2).map(t => t + .7)), words).offset, 0);
assert.equal(alignVocals(audio(starts.map(t => t + .8)), words.slice(0, 4)).offset, 0);
for (const signal of [audio([]), audio([0], duration)]) {
  assert.deepEqual(alignVocals(signal, words).adjusted, words);
}
assert.equal(alignVocals(audio(starts.map(t => t + 1)), [
  ...words, { start: 23, end: 23.8, text: "La", line: 7 },
]).offset, 0);

// Optional 8 kHz mono float32 reference. Known pauses are inserted between
// clips to measure shared lag independently of speech recognition.
if (process.argv.includes("--voice")) {
  const input = readFileSync(0);
  const voice = new Float32Array(input.buffer, input.byteOffset, input.byteLength / 4);
  assert.ok(voice.length >= 110 * rate);
  for (const delay of [-.7, .6]) {
    const signal = audio([]);
    for (const [i, start] of starts.entries()) {
      const first = (10 + 16 * i) * rate;
      signal.getChannelData(0).set(voice.subarray(first, first + .85 * rate), Math.round(rate * (start + delay)));
    }
    const result = alignVocals(signal, words);
    console.log({ referenceDelay: delay, detected: result.offset });
    assert.ok(Math.abs(result.offset - delay) < .05);
  }
}
