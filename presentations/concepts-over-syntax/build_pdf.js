// Prints the deck to a PDF: one 1920x1080 slide per page, animations off.
// Usage: node build_pdf.js /absolute/path/to/preview.html out.pdf
const { chromium } = require('playwright');
(async () => {
  const [src, out] = process.argv.slice(2);
  const b = await chromium.launch();
  const pg = await b.newPage({ viewport: { width: 1920, height: 1080 } });
  await pg.goto('file://' + src);
  await pg.addStyleTag({ content: `
    @page { size: 1920px 1080px; margin: 0; }
    html, body { background: #ffffff !important; margin: 0 !important; padding: 0 !important; }
    section { zoom: 1 !important; margin: 0 !important; box-shadow: none !important;
              break-after: page; page-break-after: always; }
    section:last-of-type { break-after: auto; page-break-after: auto; }
    *, *::before, *::after { animation: none !important; transition: none !important; }
  ` });
  await pg.evaluate(() => document.fonts.ready);
  await pg.waitForTimeout(1500);
  await pg.pdf({ path: out, width: '1920px', height: '1080px', printBackground: true,
                 margin: { top: 0, right: 0, bottom: 0, left: 0 }, preferCSSPageSize: true });
  await b.close();
})();
