import createModule from "verovio/wasm";
import { VerovioToolkit } from "verovio/esm";

const moduleReady = createModule();
async function pages(xml: string, line?: number) {
  const toolkit = new VerovioToolkit(await moduleReady);
  try {
    if (line) {
      let bar = 0;
      xml = xml.replace(/<measure [^>]+>/g, (tag) => {
        const split = bar > 0 && bar % line === 0;
        bar++;
        return split ? tag + '<print new-system="yes"/>' : tag;
      });
    }
    toolkit.setOptions({
      pageWidth: line ? (line === 1 ? 1270 : 2210) : 2100,
      pageHeight: line ? 6000 : 2870,
      scale: 40,
      ...(line
        ? {
            breaks: "encoded",
            pageMarginLeft: 40,
            pageMarginRight: 40,
            pageMarginTop: 20,
            pageMarginBottom: 20,
            adjustPageHeight: true,
            justifyVertically: false,
            minLastJustification: 0,
            spacingStaff: 12,
            spacingSystem: 7,
          }
        : {}),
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

self.onmessage = async ({ data }: MessageEvent<string | { xml: string; short: boolean }>) => {
  try {
    if (typeof data === "string") self.postMessage({ pages: await pages(data) });
    else
      self.postMessage({
        pages: await pages(data.xml, data.short ? 2 : undefined),
        mobile: data.short ? await pages(data.xml, 1) : [],
      });
  } catch {
    self.postMessage({ error: true });
  }
};
