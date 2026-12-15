declare module "signalsmith-stretch" {
  export interface StretchNode extends AudioWorkletNode {
    schedule(changes: { active: boolean; semitones: number; tonalityHz: number; outputTime?: number }): Promise<unknown>;
    latency(): Promise<number>;
  }

  export default function SignalsmithStretch(context: BaseAudioContext): Promise<StretchNode>;
}
