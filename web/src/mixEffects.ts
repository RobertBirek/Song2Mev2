export const bands = [80, 250, 1000, 4000, 12000] as const;
export const flatEq = bands.map(() => 0);
const q = 1;

// Match Web Audio peaking filters in the block-based WAV renderer. Each
// channel carries its own state across blocks, reset for the second pass.
export function equalizer(eq: number[] | undefined, rate: number) {
  const filters = bands.flatMap((frequency, index) => {
    const db = eq?.[index] ?? 0;
    if (!db) return [];
    const a = 10 ** (db / 40);
    const w = 2 * Math.PI * frequency / rate;
    const alpha = Math.sin(w) / (2 * q);
    const norm = 1 + alpha / a;
    return [{
      b0: (1 + alpha * a) / norm, b1: -2 * Math.cos(w) / norm, b2: (1 - alpha * a) / norm,
      a2: (1 - alpha / a) / norm, z1: 0, z2: 0,
    }];
  });
  return (samples: Float32Array, count: number, reset: boolean) => {
    for (const f of filters) {
      let z1 = reset ? 0 : f.z1, z2 = reset ? 0 : f.z2;
      for (let i = 0; i < count; i++) {
        const x = samples[i], y = f.b0 * x + z1;
        z1 = f.b1 * (x - y) + z2;
        z2 = f.b2 * x - f.a2 * y;
        samples[i] = y;
      }
      f.z1 = z1;
      f.z2 = z2;
    }
  };
}

export function trackEq(context: BaseAudioContext, input: GainNode, output: StereoPannerNode, eq?: number[]) {
  const filters: BiquadFilterNode[] = [];
  function update(values: number[] = flatEq) {
    if (!filters.length && values.some(db => db !== 0)) {
      let previous: AudioNode = input;
      input.disconnect(output);
      bands.forEach((frequency, i) => {
        const filter = context.createBiquadFilter();
        filter.type = "peaking";
        filter.frequency.value = frequency;
        filter.Q.value = q;
        filter.gain.value = values[i];
        previous.connect(filter);
        previous = filter;
        filters.push(filter);
      });
      previous.connect(output);
    } else {
      filters.forEach((filter, i) => filter.gain.setTargetAtTime(values[i], context.currentTime, 0.008));
    }
  }
  input.connect(output);
  update(eq);
  return { update, disconnect: () => filters.forEach(node => node.disconnect()) };
}

export const ceiling = 10 ** (-1 / 20);

// One envelope for both channels preserves panorama. Instant attack, no
// lookahead or change in timeline, exponential recovery over ~80 ms.
export class StereoLimiter {
  private gain = 1;
  private readonly release: number;

  constructor(rate: number) {
    this.release = 1 - Math.exp(-1 / (0.08 * rate));
  }

  process(left: Float32Array, right: Float32Array, count: number, reset = false) {
    let gain = reset ? 1 : this.gain;
    for (let i = 0; i < count; i++) {
      const peak = Math.max(Math.abs(left[i]), Math.abs(right[i]));
      gain += (1 - gain) * this.release;
      if (peak * gain > ceiling) gain = ceiling / peak;
      left[i] *= gain;
      right[i] *= gain;
    }
    this.gain = gain;
  }
}
