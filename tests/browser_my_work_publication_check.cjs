const assert = require('node:assert/strict');
const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE);
const {withBrowserEvidence} = require('./browser_evidence.cjs');

(async () => {
  const base = process.env.METIS_BROWSER_BASE;
  const output = process.env.METIS_BROWSER_OUTPUT;
  const manifest = await (await fetch(base + '/browser-manifest')).json();
  await withBrowserEvidence(chromium, {base, output, label:'my-work-publication',
    launchOptions:{headless:true, executablePath:process.env.METIS_BROWSER_EXECUTABLE}}, async ({newContext}) => {
    const signIn = async (username, width) => {
      const context = await newContext({viewport:{width,height:900}});
      const page = await context.newPage();
      await page.goto(base + '/login');
      await page.locator('[name=username]').fill(username);
      await page.locator('[name=password]').fill(manifest.password);
      await Promise.all([page.waitForURL(base + '/'), page.locator('button[type=submit]').click()]);
      return page;
    };
    const reader = await signIn(manifest.reader, 390);
    const publisher = await signIn(manifest.publisher, 1440);
    const tile = reader.locator('[data-my-work-metric=published]');
    const count = tile.locator('[data-my-work-count]');
    const task = publisher.locator('[data-my-work-actions] a[href^="/publish?"]');
    assert.equal(await count.textContent(), '0');
    assert.equal(await reader.locator('[data-my-work-actions] a[href^="/publish?"]').count(), 0);
    assert.equal(new URL(await task.getAttribute('href'), base).searchParams.get('document'), manifest.document);
    await publisher.screenshot({path:output + '/mijn-werk-publicatie-desktop.png'});
    await task.click();
    const form = publisher.locator('form[data-publish-form]');
    await form.getByRole('checkbox').check();
    await Promise.all([publisher.waitForURL(base + '/publish?published=yes'), form.locator('button[type=submit]').click()]);
    await reader.bringToFront();
    await reader.waitForFunction(() => Number(document.querySelector(
      '[data-my-work-metric=published] [data-my-work-count]').textContent) > 0, null, {timeout:20000});
    const total = await count.textContent();
    assert.ok(await reader.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await reader.screenshot({path:output + '/mijn-werk-publicatie-mobile.png'});
    await tile.click();
    await reader.getByRole('heading', {name:'Actieve publicaties', exact:true}).waitFor();
    assert.equal(await reader.locator('.doc-list strong').textContent(), total);
    await publisher.goto(base + '/');
    assert.equal(await task.count(), 0);
  });
})().catch(error => { console.error(error); process.exitCode = 1; });
