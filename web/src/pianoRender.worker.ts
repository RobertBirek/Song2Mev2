import createModule from "verovio/wasm";
import { VerovioToolkit } from "verovio/esm";

const moduleReady = createModule();
async function pages(xml: string) {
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

self.onmessage = async ({ data }: MessageEvent<string>) => {
  try {
    self.postMessage({ pages: await pages(data) });
  } catch {
    self.postMessage({ error: true });
  }
};
