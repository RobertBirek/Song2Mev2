import { memo } from "react";
import { riffTunings, type RiffInstrument, type RiffNote } from "./riffs";
import "./fretboard.css";

type Props = {
  instrument: RiffInstrument;
  highest: number;
  current?: RiffNote;
  sounding?: RiffNote[];
  next?: RiffNote;
};

const tuning = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];

// Keep the scale fixed while the playhead moves. Only redraw when the fingering changes.
export const Fretboard = memo(function Fretboard({ instrument, highest, current, sounding, next }: Props) {
  const strings = riffTunings[instrument];
  const sections = highest > 12 ? [0, 13] : [0];
  return <div className="fretboard" role="img" aria-label={instrument === "bass" ? "Gryf basu" : "Gryf gitary"}>
    {sections.map(first => {
      const count = first ? 12 : Math.min(12, Math.max(7, highest)) + 1;
      const columns = `repeat(${count}, minmax(0, 1fr))`;
      return <div className="neck-section" key={first}>
        <div className="fret-scale" style={{ gridTemplateColumns: columns }}>
          {Array.from({ length: count }, (_, i) => {
            const fret = first + i;
            return <div key={fret} className={fret === 0 ? "nut" : undefined}>
              {fret}
              {[3, 5, 7, 9, 12, 15, 17, 19, 21, 24].includes(fret) &&
                <i className={fret % 12 === 0 ? "octave" : undefined} />}
            </div>;
          })}
        </div>
        {strings.map((pitch, index) => {
          const string = index + 1;
          function marker(note: RiffNote | undefined, now: boolean) {
            if (note?.string !== string || note.fret === null || note.fret < first || note.fret >= first + count) return null;
            const position = `${string}:${note.fret}`;
            return <i data-now={now ? position : undefined} data-next={now ? undefined : position}
              className={now && next?.string === string && next.fret === note.fret ? "repeat-note" : undefined}
              style={{ gridColumn: note.fret - first + 1 }} />;
          }
          return <div className="neck-string" key={string} style={{ gridTemplateColumns: columns }}>
            <b>{string} {tuning[pitch % 12]}</b>
            <div style={{ height: 1 + index * 0.4 }} />
            {marker(sounding ? sounding.find(note => note.string === string) : current, true)}
            {marker(next, false)}
          </div>;
        })}
      </div>;
    })}
  </div>;
});
