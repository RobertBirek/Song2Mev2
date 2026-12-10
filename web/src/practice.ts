export type PracticeSettings = {
  startPercent: number;
  targetPercent: number;
  stepPercent: number;
  repetitions: number;
  bpm: number | null;
};

type Leg = { at: number; position: number; tempo: number; completed: number; firstFullAt: number };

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
    let index = this.legs.length - 1;
    while (index > 0 && this.legs[index].at > now) index--;
    const leg = this.legs[index];
    const length = this.end - this.start;
    const position = leg.position + Math.max(0, now - leg.at) * leg.tempo;
    const completed = leg.completed + (now < leg.firstFullAt ? 0
      : 1 + Math.floor((now - leg.firstFullAt) * leg.tempo / length));
    return {
      position: position < this.end ? position : this.start + (position - this.start) % length,
      tempo: leg.tempo,
      completed,
      partial: now < leg.firstFullAt - length / leg.tempo - 0.000001,
    };
  }
}
