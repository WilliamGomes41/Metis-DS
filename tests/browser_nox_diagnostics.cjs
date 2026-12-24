const assert = require('node:assert/strict');
const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE);
const {METIS_BROWSER_BASE:base, METIS_BROWSER_OUTPUT:output, document:sid, attempt} = process.env;

(async () => {
  const browser = await chromium.launch({executablePath:process.env.METIS_BROWSER_EXECUTABLE});
  try {
    const page = await browser.newPage();
    const frames = [], writes = [], errors = [];
    let microphones = 0;
    await page.exposeFunction('reportProbe', data => frames.push(data));
    await page.exposeFunction('reportMic', () => microphones++);
    await page.addInitScript(() => {
      navigator.mediaDevices.getUserMedia = async () => { await window.reportMic(); throw Error('unexpected mic'); };
      if (self !== top) addEventListener('load', () => window.reportProbe({
        sandbox:frameElement.getAttribute('sandbox'), owls:document.querySelectorAll('[data-care-toggle]').length
      }));
    });
    await page.goto(base + '/login');
    await page.locator('[name=username]').fill('reviewer');
    await page.locator('[name=password]').fill('fixture-only');
    await Promise.all([page.waitForURL(base+'/'),page.locator('button[type=submit]').click()]);
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => { if (r.method() !== 'GET') writes.push(new URL(r.url()).pathname); });
    await page.goto(base + '/review?' + new URLSearchParams({document:sid, attempt, task:'inventory'}));
    await page.locator('[data-care-toggle]').click();
    const panel = page.locator('#care-panel');
    const button = name => panel.getByRole('button', {name, exact:true});
    if (process.argv[2] === 'history') {
      const view = panel.locator('[data-nox-view]');
      await view.getByText(/eerdere controles/).waitFor();
      const start = view.getByRole('button', {name:'Controleer weergave',includeHidden:true});
      const detail = '/inzicht/weergavecontrole/' + process.env.CHECK_ID;
      const link = view.getByRole('link',{name:'Klaar'});
      await link.waitFor();
      assert.equal(await link.getAttribute('href'),detail);
      assert.equal(await start.count(),0);
      assert.equal(await view.locator('form').count(),0);
      assert.match(await view.innerText(),/1 geslaagd/);
      const record = await page.evaluate(async url => (await fetch(url)).json(), detail);
      assert.equal(record.id,process.env.CHECK_ID);
      await view.screenshot({path:output+'/history.png'});
      assert.ok((await fetch(base+'/browser-revoke-review',{method:'POST'})).ok);
      await button('Vernieuw status').click();
      await view.getByText(/Alleen een toegewezen reviewer/).waitFor();
      assert.equal(await view.locator('a, li, form').count(),0);
      assert.equal(await start.count(),0);
      assert.doesNotMatch(await view.innerText(),/geslaagd|Klaar|eerdere controles/);
      assert.equal(await page.evaluate(async url => (await fetch(url)).status, detail),403);
      await view.screenshot({path:output+'/revoked.png'});
      assert.deepEqual(writes,[]);
      assert.deepEqual(errors,[]);
      return;
    }
    await button('Controleer weergave').waitFor();
    assert.ok(await panel.getByText('Op deze pagina', {exact:true}).isVisible());
    assert.match(await panel.innerText(), /geen inhoudelijke beoordeling/);
    assert.deepEqual(frames, []);
    if (process.argv[2] === 'frames') {
      await button("Controleer alle pagina's").click();
      await panel.getByText(/^Bezig:/).waitFor();
      assert.ok(await button("Controleer alle pagina's").isDisabled());
      await button('Kopieer uitslag').waitFor({timeout:90000});
      assert.equal(await panel.locator('[data-deploy-page]').count(), 7);
      assert.equal(frames.length, 7);
      for (const probe of frames) assert.deepEqual(probe, {sandbox:'allow-same-origin allow-scripts', owls:0});
      assert.equal(await page.locator('iframe.care-probe').count(), 0);
      assert.deepEqual(writes, []);
    } else {
      assert.match(await panel.innerText(), /1 geslaagd, 1 afwijking\(en\), 1 niet vastgesteld/);
      const link = await panel.getByText('Klaar', {exact:true}).getAttribute('href');
      assert.equal(link, '/inzicht/weergavecontrole/' + process.env.CHECK_ID);
      const detail = await page.evaluate(async url => (await fetch(url)).json(), link);
      assert.equal(detail.id, process.env.CHECK_ID);
      assert.equal(detail.context.attempt_id, attempt);
      assert.equal(detail.snapshot_id, sid);

      // Simulate a scenario which can no longer be started. Use the actual
      // authorized history and ensure the old outcome stays identifiable.
      const history = await page.evaluate(async query => (await fetch(
        '/raad/weergavecontrole?' + new URLSearchParams(query))).json(), {document:sid, attempt});
      await page.route('**/raad/weergavecontrole?*', route => route.fulfill({
        json:{...history, form:null, reason:'not_supported'}
      }), {times:1});
      await button('Vernieuw status').click();
      await panel.getByText(/ondersteunt dit document/).waitFor();
      await page.screenshot({path:output + '/historical.png'});
      assert.equal(await button('Controleer weergave').count(), 0);
      assert.equal(await panel.getByText('Klaar', {exact:true}).count(), 1);
      assert.match(await panel.innerText(), /eerdere controles/);
      assert.equal(await panel.getByText('Klaar', {exact:true}).getAttribute('href'), link);
      assert.ok(await panel.getByText('Overzicht van documentcontroles').isVisible());
      await button('Vernieuw status').click();
      await Promise.all([page.waitForURL('**/*view_check=**'), button('Controleer weergave').click()]);
      const params = new URL(page.url()).searchParams;
      assert.equal(params.get('document'), sid);
      assert.equal(params.get('attempt'), attempt);
      await panel.getByText('In wachtrij', {exact:true}).waitFor();
      await button('Vernieuw status').click();
      await panel.getByText('In wachtrij', {exact:true}).waitFor();
      assert.equal(await panel.locator('form').count(), 0);
      // A refused refresh must remove the previous outcome. Retry is read-only.
      await page.route('**/raad/weergavecontrole?*', route => route.fulfill({status:403}), {times:1});
      await button('Vernieuw status').click();
      await panel.getByText(/De status is nu niet op te halen/).waitFor();
      assert.equal(await panel.getByText('In wachtrij', {exact:true}).count(), 0);
      await button('Vernieuw status').click();
      await panel.getByText('In wachtrij', {exact:true}).waitFor();
      assert.match(await panel.innerText(), /geen inhoudelijke beoordeling/);
      assert.deepEqual(writes, ['/inzicht/document/weergavecontrole']);
      assert.deepEqual(frames, []);
    }
    await page.screenshot({path:output + '/' + process.argv[2] + '.png'});
    assert.equal(microphones, 0);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
