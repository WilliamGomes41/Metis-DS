const { chromium } = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');

(async () => {
  const base = process.env.METIS_BROWSER_BASE;
  const output = process.env.METIS_BROWSER_OUTPUT;
  const fixture = await (await fetch(base + '/browser-manifest')).json();
  const browser = await chromium.launch({ executablePath: process.env.METIS_BROWSER_EXECUTABLE, headless: true });
  const builder = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const operator = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  async function login(page, username) {
    await page.goto(base + '/login');
    await page.locator('[name=username]').fill(username);
    await page.locator('[name=password]').fill(fixture.password);
    await Promise.all([page.waitForURL(u => u.pathname === '/'), page.locator('button[type=submit]').click()]);
  }
  await login(builder, 'builder');
  await builder.goto(base + '/annotations/build?' + new URLSearchParams({
    document: fixture.document, attempt: fixture.attempt,
  }));
  const stopped = builder.locator('[data-build-step="2"][data-step-state="stopped"]');
  assert.match(await stopped.innerText(), /Technisch beheer/);
  assert.equal(await stopped.locator('details[open]').count(), 0);
  assert.equal(await stopped.getByRole('link').count(), 0);
  assert.ok(await builder.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await builder.screenshot({ path: output + '/technical-stop-mobile.png', fullPage: true });

  await login(operator, 'primary');
  await operator.getByRole('link', { name: /Open herstelactie/ }).click();
  await operator.getByRole('heading', { name: 'Herstelactie bouwopdracht' }).waitFor();
  assert.equal(await operator.getByText('Menselijke opbouw', { exact: true }).count(), 0);
  await operator.screenshot({ path: output + '/technical-management-desktop.png', fullPage: true });
  await operator.getByLabel('Behandelaar').focus();
  await operator.keyboard.press('ArrowDown');
  await operator.keyboard.press('Tab');
  assert.equal(await operator.locator('select[name=recipient]').inputValue(), fixture.recipient);
  await Promise.all([operator.waitForURL(u => u.pathname === '/'), operator.keyboard.press('Enter')]);
  assert.equal(await operator.getByRole('link', { name: /Open herstelactie/ }).count(), 0);

  await builder.goto(base + '/');
  await builder.getByRole('link', { name: /Open actuele Documentcontrole/ }).click();
  await builder.getByRole('heading', { name: 'Geselecteerde kennisobjecten' }).waitFor();
  await builder.locator('[data-build-recovery]').getByText(/kon de vastgelegde bron/).waitFor();
  await browser.close();
})().catch(error => {
  console.error(error);
  process.exit(1);
});
