import type { Score } from "./piano";

export async function sheetPdf(images: string[], s: Score, title: string, short = false) {
  const { jsPDF } = await import("jspdf");
  const { loadFont } = await import("./songbookPdf");
  const doc = new jsPDF({
    unit: "mm",
    format: "a4",
    orientation: short ? "landscape" : "portrait",
    putOnlyUsedFonts: true,
  });
  doc.addFileToVFS("Lato.ttf", await loadFont());
  doc.addFont("Lato.ttf", "Lato", "normal");
  doc.setFont("Lato");
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d")!;
  for (const [i, svg] of images.entries()) {
    if (i) doc.addPage();
    doc.setFontSize(13);
    const heading = doc.splitTextToSize(title, short ? 220 : 145) as string[];
    doc.text(heading.length > 1 ? heading[0].trimEnd() + "…" : heading[0] || "Pianino", 10, 9);
    doc
      .setFontSize(10)
      .text(`${+s.bpm.toFixed(2)} BPM · ${s.beats}/4 · ${i + 1}/${images.length}`, short ? 287 : 200, 9, {
        align: "right",
      });
    const img = new Image();
    img.src = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
    try {
      await img.decode();
      const scale = short
        ? Math.min(277 / img.naturalWidth, 138 / img.naturalHeight)
        : 208 / img.naturalWidth;
      const width = img.naturalWidth * scale,
        height = img.naturalHeight * scale;
      canvas.width = Math.round(width * 10);
      canvas.height = Math.round(height * 10);
      ctx.fillStyle = "white";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      doc.addImage(
        canvas,
        "PNG",
        short ? (297 - width) / 2 : 1,
        short ? 21 : 12,
        width,
        height,
        undefined,
        "FAST",
      );
    } finally {
      URL.revokeObjectURL(img.src);
    }
    if (short) {
      doc.setFontSize(13).text("Ćwiczenie z MP3 · cztery przebiegi", 10, 172);
      doc
        .setFontSize(11)
        .text(
          [
            "1. Posłuchaj obu rąk. Przed każdym wejściem usłyszysz odliczanie (" + s.beats + ").",
            "2 i 3. Zagraj prawą ręką. W nagraniu zostaje partia lewej ręki.",
            "4. Porównaj swoją grę z obiema rękami w nagraniu.",
          ],
          10,
          180,
          { lineHeightFactor: 1.55 },
        );
    }
  }
  return doc;
}

export async function pdf(images: string[], s: Score, title: string, filename = "pianino") {
  (await sheetPdf(images, s, title)).save(filename + ".pdf");
}
