import { assessGuitar, type GuitarInput } from "./guitarCoach";

self.onmessage = ({ data }: MessageEvent<GuitarInput>) => self.postMessage(assessGuitar(data));
