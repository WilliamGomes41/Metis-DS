const assert = require('node:assert/strict');
const { chromium } = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');

async function openNewDocument(page, base, title) {
  await page.goto(base + '/ingest');
  await page.locator('[name=file]').setInputFiles({
    name: title + '.html', mimeType: 'text/html',
    buffer: Buffer.from('<h1>' + title + '</h1><p>Beoordeel de huid.</p>'),
  });
  await page.locator('[name=title]').fill(title);
  await page.locator('[name=version]').fill('1');
  await page.locator('[name=date]').fill('2026-11-29');
  await page.locator('[name=class_]').selectOption('richtlijn');
  await page.locator('[name=family]').fill(title);
  await page.locator('[name=review_option][value=uploader_sole]').check();
  await page.locator('#ingest-submit').click();
  await page.getByRole('button', {name: 'Bron openen voor annotatie', exact: true}).click();
  await page.getByRole('button', {name: 'Bevestig en ga annoteren', exact: true}).click();
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  return page.evaluate(() => ({
    document: new URL(location.href).searchParams.get('document'),
    scripts: performance.getEntriesByType('resource')
      .filter(entry => new URL(entry.name).pathname.startsWith('/annotations/assets/'))
      .map(entry => ({url: entry.name, transfer: entry.transferSize, bytes: entry.decodedBodySize}))
      .sort((a, b) => a.url.localeCompare(b.url)),
  }));
}

(async () => {
  const base = process.env.METIS_BROWSER_BASE;
  const manifest = await (await fetch(base + '/browser-manifest')).json();
  const browser = await chromium.launch({executablePath: process.env.METIS_BROWSER_EXECUTABLE});
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
    await page.goto(base + '/login');
    await page.locator('[name=username]').fill(manifest.username);
    await page.locator('[name=password]').fill(manifest.password);
    await page.locator('button[type=submit]').click();
    const first = await openNewDocument(page, base, 'Eerste bron');
    await page.screenshot({path: process.env.METIS_BROWSER_OUTPUT + '/cache-desktop.png'});
    await page.setViewportSize({width: 390, height: 900});
    const second = await openNewDocument(page, base, 'Tweede bron');
    await page.screenshot({path: process.env.METIS_BROWSER_OUTPUT + '/cache-mobile.png'});
    assert.ok(first.document && second.document && first.document !== second.document);
    assert.equal(first.scripts.length, 2);
    assert.deepEqual(first.scripts.map(s => s.url), second.scripts.map(s => s.url));
    assert.ok(first.scripts.every(s => s.transfer > 0 && s.bytes > 0));
    assert.ok(second.scripts.every(s => s.transfer === 0 && s.bytes > 0));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
