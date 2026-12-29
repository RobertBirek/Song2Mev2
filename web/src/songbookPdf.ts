import { jsPDF } from "jspdf";
import type { Sheet } from "./songbook";

export async function loadFont() {
  const response = await fetch("/Lato-Regular.ttf");
  if (!response.ok) throw new Error("Font unavailable");
  const data = new Uint8Array(await response.arrayBuffer());
  let font = "";
  for (let i = 0; i < data.length; i += 8192) font += String.fromCharCode(...data.subarray(i, i + 8192));
  return btoa(font);
}

export async function songbookPdf(sheet: Sheet, title: string, guitar: boolean, capo: number, semitones: number) {
  const doc = new jsPDF({ unit: "mm", format: "a4", putOnlyUsedFonts: true });
  doc.addFileToVFS("Lato.ttf", await loadFont());
  doc.addFont("Lato.ttf", "Lato", "normal");
  doc.setFont("Lato");
  const left = 16, right = 194, width = right - left;
  const instrument = guitar ? `Gitara · Kapodaster: ${capo || "brak"}` : "Pianino";
  let y = 0;
  function header() {
    doc.setFontSize(16).setTextColor("#152436");
    const heading: string[] = doc.splitTextToSize(title, width);
    doc.text(heading.slice(0, 3), left, 18);
    y = 18 + Math.min(heading.length, 3) * 7;
    doc.setFontSize(10).setTextColor("#475362");
    doc.text(`${instrument} · Transpozycja: ${semitones > 0 ? "+" : ""}${semitones}`, left, y);
    doc.text(`Song2Me   /   ${doc.getNumberOfPages()}`, right, y, { align: "right" });
    doc.setDrawColor("#9aafbd").line(left, y + 3, right, y + 3);
    y += 12;
  }
  header();
  const top = y;
  for (const line of sheet.lines) {
    let x = left;
    for (const cell of line) {
      const columns = cell.parts.map(part => {
        const chord = part.markers.map(m => m.chord || "—").join("  ");
        const size = Math.max(chord ? doc.setFontSize(11).getTextWidth(chord) + 1 : 0,
          doc.setFontSize(14).getTextWidth(part.text));
        return { chord, text: part.text, size };
      });
      const total = columns.reduce((sum, column) => sum + column.size, 0);
      if (x > left && x + total > right) { x = left; y += 14; }
      for (const column of columns) {
        const chords: string[] = doc.setFontSize(11).splitTextToSize(column.chord, width);
        const words: string[] = doc.setFontSize(14).splitTextToSize(column.text, width);
        const size = Math.min(width, column.size);
        if (x > left && x + size > right) { x = left; y += 14; }
        // Stack dense changes above the lyric. Repeat its label on a page
        // break only if this single column is taller than a whole page.
        const height = 6 * (chords.length + Math.max(1, words.length) - 1);
        if (y + height > 282 && y > top) { doc.addPage(); header(); x = left; }
        for (let i = 0; i < chords.length; i++) {
          if (i) {
            if (y + 12 > 282) {
              if (words[0]) doc.setFontSize(14).setTextColor("#152436").text(words[0], x, y + 6);
              doc.addPage(); header(); x = left;
            } else y += 6;
          }
          if (chords[i]) doc.setFontSize(11).setTextColor("#006652").text(chords[i], x, y);
        }
        for (let i = 0; i < words.length; i++) {
          if (i) y += 6;
          if (y + 6 > 282) { doc.addPage(); header(); x = left; }
          if (words[i]) doc.setFontSize(14).setTextColor("#152436").text(words[i], x, y + 6);
        }
        x += size;
      }
      x += 2;
    }
    y += 15;
  }
  return doc.output("blob");
}
