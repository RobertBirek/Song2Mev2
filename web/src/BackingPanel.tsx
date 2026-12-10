import { useState } from "react";
import { chordParts, editableChords } from "./harmony";

type Props = { download: (blob: Blob, name: string) => void };
const intervals: Record<string, number[]> = {
  "": [0, 4, 7], m: [0, 3, 7], "7": [0, 4, 7, 10], maj7: [0, 4, 7, 11], m7: [0, 3, 7, 10],
};

export function BackingPanel({ download }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function generate(values: FormData) {
    const bpm = Number(values.get("bpm"));
    const beats = Number(values.get("meter"));
    const chords = String(values.get("chords")).trim().split(/\s*[|\s]\s*/).filter(Boolean);
    setError("");
    const unknown = chords.find((chord) => !editableChords.includes(chord));
    if (unknown || !chords.length || chords.length > 64) {
      setError(unknown ? `Nieobsługiwany akord: ${unknown}. Użyj zapisu np. C#, Bb, Am, G7, Fmaj7 lub Dm7.`
        : "Podaj od 1 do 64 akordów, po jednym na takt.");
      return;
    }
    setBusy(true);
    try {
      const { Midi } = await import("@tonejs/midi");
      const midi = new Midi();
      midi.header.setTempo(bpm);
      midi.header.timeSignatures = [{ ticks: 0, timeSignature: [beats, 4], measures: 0 }];
      const bar = midi.header.ppq * beats;
      const chordsTrack = midi.addTrack();
      chordsTrack.name = "Akordy";
      const bass = midi.addTrack();
      bass.name = "Bas";
      bass.channel = 1;
      bass.instrument.number = 33;
      chords.forEach((chord, index) => {
        const { pitch, quality } = chordParts(chord);
        const ticks = index * bar;
        // End before the boundary so repeated notes retrigger in MIDI players.
        const durationTicks = bar - 1;
        for (const interval of intervals[quality]) {
          chordsTrack.addNote({ midi: 48 + pitch + interval, ticks, durationTicks, velocity: 0.72 });
        }
        bass.addNote({ midi: 36 + pitch, ticks, durationTicks, velocity: 0.65 });
      });
      download(new Blob([new Uint8Array(midi.toArray())], { type: "audio/midi" }), "podklad.mid");
    } catch {
      setError("Nie udało się utworzyć podkładu MIDI.");
    } finally { setBusy(false); }
  }

  return <section className="preview-card">
    <h3>Zagraj moje akordy</h3>
    <p>Wpisz po jednym akordzie na takt. Song2Me przygotuje ścieżki akordów i basu w zadanym tempie.
      Plik MIDI otworzysz w odtwarzaczu lub edytorze muzycznym.</p>
    <form className="practice-tempo" onSubmit={(event) => {
      event.preventDefault();
      if (!busy) void generate(new FormData(event.currentTarget));
    }}>
      <label>BPM podkładu <input type="number" name="bpm" min="30" max="300" defaultValue="100" required /></label>
      <label>Metrum <select name="meter" defaultValue="4">
        <option value="2">2/4</option><option value="3">3/4</option><option value="4">4/4</option>
      </select></label>
      <label>Akordy podkładu <input name="chords" maxLength={520} defaultValue="Am | F | C | G" required /></label>
      <button disabled={busy}>Pobierz podkład MIDI</button>
    </form>
    {error && <p role="alert">{error}</p>}
  </section>;
}
