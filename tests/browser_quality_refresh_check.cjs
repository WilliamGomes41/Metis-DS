const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');

(async () => {
  const base = process.env.METIS_BROWSER_BASE;
  const user = await (await fetch(base + '/browser-manifest')).json();
  const browser = await chromium.launch({executablePath: process.env.METIS_BROWSER_EXECUTABLE});
  try {
    const page = await browser.newPage();
    await page.goto(base + '/login');
    await page.locator('[name=username]').fill(user.username);
    await page.locator('[name=password]').fill(user.password);
    await Promise.all([page.waitForURL(url => url.pathname !== '/login'), page.locator('[type=submit]').click()]);
    for (const width of [1440, 390]) {
      await page.setViewportSize({width, height: 900});
      await page.goto(base + '/inzicht?tab=kwaliteit');
      const status = page.locator('#q-status');
      await status.filter({hasText: 'Berekend op'}).waitFor();
      assert.equal(await page.locator('#q-route select').isVisible(), false);
      const before = await status.innerText();
      const links = page.locator('#q-flow a');
      assert.equal(await links.count(), 3);
      const frozen = new URL(await links.first().getAttribute('href'), base).searchParams.get('measurement');
      await links.first().click();
      await page.getByRole('heading', {name:'Uitspraken', exact:true}).waitFor();
      assert.equal(new URL(page.url()).searchParams.get('measurement'), frozen);
      await page.goBack();
      await status.filter({hasText: before}).waitFor();
      await Promise.all([page.waitForResponse(res => res.url().includes('/inzicht/api/quality')),
                         page.getByRole('button', {name: 'Verversen'}).click()]);
      await status.filter({hasText: before}).waitFor();
      await status.scrollIntoViewIfNeeded();
      await page.screenshot({path: process.env.METIS_BROWSER_OUTPUT + '/grafiek-' + width + '.png'});
      await page.locator('#q-table').click();
      await page.getByText(/Berekend op/).first().waitFor();
      await Promise.all([page.waitForNavigation(), page.getByRole('button', {name: 'Verversen'}).click()]);
      await page.locator('time').first().scrollIntoViewIfNeeded();
      await page.screenshot({path: process.env.METIS_BROWSER_OUTPUT + '/tabel-' + width + '.png'});
      await page.goto(base + '/inzicht?tab=kwaliteit');
      await status.filter({hasText: 'Berekend op'}).waitFor();
      await page.route('**/inzicht/api/quality*', route => route.fulfill({
        status: 403, contentType: 'application/json', body: JSON.stringify({error: 'Geen toegang'})
      }));
      await page.getByRole('button', {name: 'Verversen'}).click();
      await status.filter({hasText: 'Geen toegang'}).waitFor();
      assert.equal(await page.locator('#q-body').isVisible(), false);
      await page.unroute('**/inzicht/api/quality*');
      await page.goto(base + '/inzicht?tab=kwaliteit&analysis=review');
      await status.filter({hasText: 'Berekend op'}).waitFor();
      assert.equal(await page.locator('#q-route select').isVisible(), true);
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
