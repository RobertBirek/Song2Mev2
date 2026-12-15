import { analyzeVoice, type CoachInput } from "./vocalCoach";

self.onmessage = ({ data }: MessageEvent<CoachInput>) => {
  self.postMessage(analyzeVoice(data));
};
