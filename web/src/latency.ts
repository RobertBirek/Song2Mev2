// The same swept tone is played three times. Its changing frequency helps
// distinguish it from speech, music, steady hum and isolated transients.
const interval = .8;
const lead = .3;
const repeats = 3;

export function calibrationTone(context: AudioContext) {
  const rate = context.sampleRate;
  const buffer = context.createBuffer(1, Math.ceil((lead + repeats * interval) * rate), rate);
  const channel = buffer.getChannelData(0);
  const tone = new Float32Array(Math.round(.045 * rate));
  for (let i = 0; i < tone.length; i++) {
    const t = i / rate;
    const window = Math.sin(Math.PI * i / tone.length) ** 2;
    tone[i] = .12 * window * Math.sin(2 * Math.PI * (650 * t + 24000 * t * t));
  }
  for (let i = 0; i < repeats; i++) channel.set(tone, Math.round((lead + i * interval) * rate));
  return { buffer, tone };
}

export function estimateLatency(samples: Float32Array, tone: Float32Array, rate: number) {
  const stride = Math.max(1, Math.floor(rate / 11025));
  let norm = 0;
  for (let j = 0; j < tone.length; j += stride) norm += tone[j] ** 2;
  const delays: number[] = [];
  for (let i = 0; i < repeats; i++) {
    const from = Math.round((lead + i * interval) * rate);
    const end = Math.min(samples.length - tone.length, from + Math.floor(.7 * rate));
    let best = .35, delay = -1;
    for (let start = from; start <= end; start += stride) {
      let dot = 0, power = 0;
      for (let j = 0; j < tone.length; j += stride) {
        const sample = samples[start + j];
        dot += sample * tone[j];
        power += sample * sample;
      }
      if (power < .000001 * tone.length / stride) continue;
      const correlation = Math.abs(dot) / Math.sqrt(norm * power);
      if (correlation > best) {
        best = correlation;
        delay = (start - from) / rate;
      }
    }
    if (delay >= 0) delays.push(delay);
  }
  // Reject unstable or missing responses instead of applying an arbitrary offset.
  delays.sort((a, b) => a - b);
  for (let i = 1; i < delays.length; i++) {
    if (delays[i] - delays[i - 1] <= .008) {
      return delays.length === 3 ? delays[1] : (delays[0] + delays[1]) / 2;
    }
  }
  throw new Error("Brak powtarzalnego sygnału. Zbliż słuchawkę do mikrofonu i spróbuj ponownie w ciszy.");
}
