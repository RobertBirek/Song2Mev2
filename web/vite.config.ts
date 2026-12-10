import { defineConfig } from "vite";

export default defineConfig({
  optimizeDeps: {
    exclude: ["signalsmith-stretch"],
    include: ["@spotify/basic-pitch", "@tensorflow/tfjs", "@tensorflow/tfjs-backend-wasm", "@tonejs/midi", "fft.js"],
  },
  plugins: [{
    name: "signalsmith-scheduled-tempo",
    transform(code, id) {
      if (!id.split("?", 1)[0].endsWith("/signalsmith-stretch/SignalsmithStretch.mjs")) return;
      // 1.3.2 evicts queued pitch changes using the requested time instead of
      // the worklet clock, applying future changes as soon as they are queued.
      const prune = "this.timeMap[1].output <= outputTime";
      const scheduling = code.indexOf(prune);
      if (scheduling < 0) this.error("Sprawdź poprawkę harmonogramu po aktualizacji Signalsmith Stretch.");
      return code.slice(0, scheduling) + code.slice(scheduling).replace(prune,
        "this.timeMap[1].output <= currentTime + this.outputLatencySeconds");
    },
  }],
});
