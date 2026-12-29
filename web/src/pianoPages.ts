import createModule from "verovio/wasm";
import { VerovioToolkit } from "verovio/esm";
import type { Score } from "./piano";

const moduleReady = createModule();
export async function pages(xml: string) {
  const toolkit = new VerovioToolkit(await moduleReady);
  try {
    toolkit.setOptions({
      pageWidth: 2100,
      pageHeight: 2870,
      scale: 40,
      header: "none",
      footer: "none",
      mnumInterval: 1,
    });
    if (!toolkit.loadData(xml)) throw Error("Nie udało się złożyć partytury.");
    return Array.from({ length: toolkit.getPageCount() }, (_, i) => toolkit.renderToSVG(i + 1));
  } finally {
    toolkit.destroy();
  }
}

export async function pdf(images: string[], s: Score, title: string) {
  const { jsPDF } = await import("jspdf");
  const { loadFont } = await import("./songbookPdf");
  const doc = new jsPDF({ unit: "mm", format: "a4", putOnlyUsedFonts: true });
  doc.addFileToVFS("Lato.ttf", await loadFont());
  doc.addFont("Lato.ttf", "Lato", "normal");
  doc.setFont("Lato");
  const canvas = document.createElement("canvas");
  canvas.width = 2100;
  canvas.height = 2870;
  const ctx = canvas.getContext("2d")!;
  for (const [i, svg] of images.entries()) {
    if (i) doc.addPage();
    doc.setFontSize(13).text(title, 10, 9, { maxWidth: 145 });
    doc
      .setFontSize(10)
      .text(`${s.bpm} BPM · ${s.beats}/4 · ${i + 1}/${images.length}`, 200, 9, { align: "right" });
    const img = new Image();
    img.src = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
    try {
      await img.decode();
      ctx.fillStyle = "white";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      doc.addImage(canvas, "PNG", 1, 12, 208, 284, undefined, "FAST");
    } finally {
      URL.revokeObjectURL(img.src);
    }
  }
  doc.save("pianino.pdf");
}
