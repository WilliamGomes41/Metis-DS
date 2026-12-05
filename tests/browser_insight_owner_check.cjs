const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
(async () => {
  const base = process.env.METIS_BROWSER_BASE;
  const m = await (await fetch(base + '/browser-manifest')).json();
  const browser = await chromium.launch({executablePath: process.env.METIS_BROWSER_EXECUTABLE});
  const page = await browser.newPage();
  await page.goto(base + '/login');
  await page.locator('[name=username]').fill(m.username);
  await page.locator('[name=password]').fill(m.password);
  await Promise.all([page.waitForURL(u => u.pathname !== '/login'), page.locator('button[type=submit]').click()]);
  const state = async () => (await page.request.get(base + '/browser-owner-state')).json();
  const before = await state();
  async function proof(stage, width) {
    const size = await page.evaluate(() => [innerWidth, document.documentElement.scrollWidth]);
    assert.ok(size[1] <= size[0] + 1, `${stage}-${width}: ${size}`);
    assert.equal(await page.locator('form form').count(), 0);
    await page.screenshot({path: `${process.env.METIS_BROWSER_OUTPUT}/${stage}-${width}.png`, fullPage: true});
  }
  for (const width of [1440, 390]) {
    await page.setViewportSize({width, height: 1000});
    await page.goto(base + '/tree');
    const card = page.locator('#documents details.document-row').filter({
      has: page.locator('a[href^="/tree?document=' + encodeURIComponent(m.document) + '"]')
    });
    await card.locator('summary').first().click();
    await proof('document-card', width);
    await card.getByRole('link', {name: 'Bekijk bewijs en downloads'}).click();
    assert.equal(new URL(page.url()).pathname, '/tree');
    assert.equal(await page.locator('#bewijs h3').filter({hasText: 'Bewijs en downloads'}).count(), 1);
    assert.equal(await page.locator('#bewijs a[href^="/inzicht/document/passages?"]').count(), 2);
    assert.equal(await page.locator('#bewijs a[href^="/inzicht/document/verwerkingsbewijs?"]').count(), 1);
    assert.equal(await page.locator('#verwerking, #acties').count(), 0);
    await proof('document-evidence', width);
    await page.goto(base + '/inzicht/document?document=' + encodeURIComponent(m.document));
    assert.equal(new URL(page.url()).pathname, '/tree');
    await proof('evidence-bookmark', width);
    assert.deepEqual(await state(), before, 'evidence GETs and bookmarks preserve durable work');
  }
  await browser.close();
})().catch(error => { console.error(error); process.exit(1); });
