// Print every page's text items as [text, x0, top, x1, bottom], JSON. usage: node pdfjs_items.mjs PDFJS_DIR FILE PAGES
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const [, , folder, file, limit] = process.argv;
const entry = `${folder}/node_modules/pdfjs-dist/legacy/build/pdf.mjs`;
const { getDocument } = await import(pathToFileURL(entry).href);
const doc = await getDocument({ data: new Uint8Array(readFileSync(file)), verbosity: 0 }).promise;
const count = Math.min(Number(limit) || doc.numPages, doc.numPages);
const pages = [];
for (let number = 1; number <= count; number += 1) {
  const page = await doc.getPage(number);
  const { height } = page.getViewport({ scale: 1 });
  const { items } = await page.getTextContent();
  const shown = items.filter((item) => item.str && item.str.trim());
  pages.push(
    shown.map(({ str, transform: [, , , , x, y], width, height: size }) => [
      str.trim(),
      x,
      height - y - size,
      x + width,
      height - y,
    ]),
  );
}
console.log(JSON.stringify(pages));
