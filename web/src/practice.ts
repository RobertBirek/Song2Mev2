export type PracticeSettings = {
  startPercent: number;
  targetPercent: number;
  stepPercent: number;
  repetitions: number;
  bpm: number | null;
};

type PlaybackLeg = { at: number; position: number; tempo: number };
export const riffLadder: PracticeSettings = {
  startPercent: 60, targetPercent: 100, stepPercent: 10, repetitions: 4, bpm: null,
};
type Leg = PlaybackLeg & { completed: number; firstFullAt: number };

export type PracticePlayback = { clock: number; start: number; end: number; legs: PlaybackLeg[] };

export function legAt<T extends PlaybackLeg>(legs: T[], now: number) {
  let index = legs.length - 1;
  while (index > 0 && legs[index].at > now) index--;
  return legs[index];
}

export function loopPosition(leg: PlaybackLeg, start: number, end: number, now: number) {
  const position = leg.position + Math.max(0, now - leg.at) * leg.tempo;
  return position < end ? position : start + (position - start) % (end - start);
}

export class PracticeTimeline {
  readonly legs: Leg[] = [];

  constructor(
    private start: number, private end: number, at: number, position: number,
    completed: number, partial: boolean, settings: PracticeSettings,
  ) {
    const length = end - start;
    const tempoAt = (count: number) => Math.min(settings.targetPercent,
      settings.startPercent + Math.floor(count / settings.repetitions) * settings.stepPercent) / 100;
    let tempo = tempoAt(completed);
    let firstFullAt = at + (end - position + (partial ? length : 0)) / tempo;
    this.legs.push({ at, position, tempo, completed, firstFullAt });
    while (tempo < settings.targetPercent / 100) {
      const remaining = settings.repetitions - completed % settings.repetitions;
      at = firstFullAt + (remaining - 1) * length / tempo;
      completed += remaining;
      tempo = tempoAt(completed);
      firstFullAt = at + length / tempo;
      this.legs.push({ at, position: start, tempo, completed, firstFullAt });
    }
  }

  progress(now: number) {
    const leg = legAt(this.legs, now);
    const length = this.end - this.start;
    const completed = leg.completed + (now < leg.firstFullAt ? 0
      : 1 + Math.floor((now - leg.firstFullAt) * leg.tempo / length));
    return {
      position: loopPosition(leg, this.start, this.end, now),
      tempo: leg.tempo,
      completed,
      partial: now < leg.firstFullAt - length / leg.tempo - 0.000001,
    };
  }

  rehearsalEnd() {
    const last = this.legs[this.legs.length - 1];
    const remaining = riffLadder.repetitions - last.completed % riffLadder.repetitions;
    return last.firstFullAt + (remaining - 1) * (this.end - this.start) / last.tempo;
  }
}
