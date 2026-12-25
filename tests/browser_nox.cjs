const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE);
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {METIS_BROWSER_BASE:base, METIS_BROWSER_OUTPUT:output} = process.env;
const read = async path => (await fetch(base + path)).json();

async function single(page, owl, panel) {
  const paths = await page.locator('nav.rooms a').evaluateAll(nodes => nodes.map(n => n.pathname));
  assert.ok(paths.includes('/') && paths.includes('/review'));
  for (const path of [...paths, '/inzicht']) {
    await page.goto(base + path);
    await page.reload();
    assert.equal(new URL(page.url()).pathname, path);
    assert.equal(await owl.count(), 1);
    assert.equal(await page.getByRole('button', {name:/^Open Nox:/}).count(), 1);
    const image = owl.locator('img');
    await image.evaluate(img => img.decode());
    const url = await image.evaluate(img => img.src);
    assert.equal(new URL(url).pathname, '/brand/nox.png');
    assert.deepEqual(await (await page.request.get(url)).body(), fs.readFileSync('assets/brand/nox.png'));
    await owl.click();
    await panel.waitFor();
    assert.ok(await panel.isVisible());
    await page.reload();
    assert.ok(await panel.isVisible());
    assert.equal(await page.evaluate(() => window.micStarts), 0);
    assert.equal(await owl.count(), 1);
    await page.keyboard.press('Escape');
    assert.ok(await owl.isVisible());
  }
  await owl.click();
  await panel.waitFor();
  await page.evaluate(() => new Promise(resolve => {
    const frame = document.createElement('iframe');
    frame.sandbox = 'allow-same-origin allow-scripts';
    frame.onload = () => resolve();
    frame.src = '/review';
    document.body.append(frame);
  }));
  const probe = page.frames().find(frame => frame.url() === base + '/review');
  assert.equal(await probe.locator('[data-care-companion][data-ready]').count(), 1);
  assert.equal(await probe.locator('[data-care-toggle]').count(), 0);
}

async function help(page, owl, panel) {
  for (const allowed of [true, false]) {
    await page.goto(base + '/?document=example&attempt=two');
    await page.route('**/raad/weergavecontrole?*', route => route.fulfill({json:allowed
      ? {available:true, form:{document:'example', attempt:'two'}}
      : {available:false, reason:'not_named_reviewer'}}), {times:1});
    const requests = [];
    const record = req => requests.push([req.method(), new URL(req.url()).pathname + new URL(req.url()).search]);
    page.on('request', record);
    const notices = page.waitForResponse(base + '/raad/meldingen');
    await owl.click();
    assert.ok((await notices).ok());
    await panel.locator('[aria-busy=false]').waitFor();
    for (const name of ['Op deze pagina','Meldingen','Weergavecontrole','Controle na deploy']) {
      assert.ok(await panel.getByRole('heading', {name, exact:true}).isVisible());
    }
    assert.match(await panel.locator('.care-report').inputValue(), /Pagina: \/\?document=example&attempt=two/);
    assert.equal(await panel.locator('form[action="/inzicht/document/weergavecontrole"]').count(), Number(allowed));
    assert.deepEqual(requests.sort(), [['GET','/raad/meldingen'],['GET','/raad/weergavecontrole?document=example&attempt=two']]);
    page.off('request', record);
    await page.keyboard.press('Escape');
    assert.ok(await panel.isHidden());
    assert.ok(await owl.evaluate(button => button === document.activeElement));
    assert.equal(await page.evaluate(() => window.micStarts), 0);
    assert.equal(await panel.getAttribute('aria-labelledby'), 'care-title');
    assert.equal(await panel.locator('#care-title').innerText(), 'Nox');
  }
}

async function offline(page, owl, panel) {
  await page.setViewportSize({width:390,height:844});
  const requests = [];
  await page.route('**/*', route => {
    requests.push([route.request().method(), route.request().url()]);
    return route.abort();
  });
  await owl.click();
  await panel.getByText(/Meldingen zijn nu niet op te halen/).waitFor();
  await panel.getByText('Melding opstellen').click();
  const draft = panel.getByLabel('Tekst van de melding');
  await draft.fill('Lokaal concept');
  assert.equal(await draft.inputValue(), 'Lokaal concept');
  await page.screenshot({path:output + '/offline.png'});
  await page.keyboard.press('Escape');
  assert.ok(await panel.isHidden());
  assert.deepEqual(requests, [['GET',base + '/raad/meldingen']]);
}

async function cards(page, owl) {
  for (const [profile, sid] of Object.entries(await read('/browser-cards'))) {
    await page.goto(base + '/annotations?document=' + sid);
    const tree = profile === 'beslisboom';
    if (tree) {
      await page.locator('#tree-units input:enabled').first().click();
      await page.getByText('Wijzigingen nog niet opgeslagen.').waitFor();
    } else {
      await page.locator('#annotation-question').locator('input[value=factual_finding]').click();
    }
    const source = page.locator(tree ? '#tree-units legend' : '[data-source-block]').last();
    const checked = !tree && page.waitForResponse(r => r.url().includes('/annotations/check?'));
    await source.dblclick();
    if (!tree) {
      await checked;
      await page.locator('#annotation-saved-summary').filter({hasText:'1 annotatie opgeslagen'}).waitFor();
    }
    const snapshot = () => page.evaluate(() => ({
      selection:getSelection().toString(),
      offsets:[getSelection().anchorOffset, getSelection().focusOffset],
      controls:Array.from(document.querySelectorAll('main input, main select, main textarea'), n => [n.value,n.checked]),
      text:document.querySelector('main').innerText
    }));
    const before = await snapshot();
    assert.ok(before.selection.trim());
    const state = await read('/browser-domain-state');
    const requests = [];
    const record = req => requests.push([req.method(), new URL(req.url()).pathname]);
    page.on('request', record);
    await page.screenshot({path:output + '/' + profile + '.png'});
    await owl.click();
    await page.locator('.care-panel [aria-busy=false]').waitFor({state:'attached'});
    const off = key => process.env['METIS_NOX_'+key] === '0';
    if (off('COMMANDS')) assert.equal(await page.locator('#nox-command').count(),0);
    if (off('SPEECH')) {
      assert.equal(await page.locator('.nox-speech').count(),0);
      assert.equal(await page.locator('#nox-command').count(),1);
    }
    if (off('FOLLOW')) assert.equal(await page.locator('.care-movement button').count(),0);
    assert.deepEqual(await snapshot(), before);
    await page.screenshot({path:output + '/' + profile + '-open.png'});
    await page.keyboard.press('Escape');
    await page.evaluate(() => new Promise(requestAnimationFrame));
    page.off('request',record);
    assert.ok(await page.locator('#care-panel').isHidden());
    assert.equal(await page.evaluate(() => window.micStarts), 0);
    assert.deepEqual(await snapshot(), before);
    assert.deepEqual(requests.sort(), [['GET','/raad/meldingen'],['GET','/raad/weergavecontrole']]);
    assert.deepEqual(await read('/browser-domain-state'), state);
  }
}

(async () => {
  const browser = await chromium.launch({executablePath:process.env.METIS_BROWSER_EXECUTABLE});
  try {
    const context = await browser.newContext({hasTouch:process.argv[2] === 'gesture'});
    const page = await context.newPage();
    page.setDefaultTimeout(7500);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => {
      window.micStarts = 0;
      navigator.mediaDevices.getUserMedia = async () => { window.micStarts++; throw Error('Unexpected microphone'); };
    });
    const manifest = await read('/browser-manifest');
    await page.goto(base + '/login');
    const owl = page.locator('[data-care-toggle]');
    assert.equal(await owl.count(), 0);
    await page.locator('[name=username]').fill(manifest.author);
    await page.locator('[name=password]').fill(manifest.password);
    await Promise.all([page.waitForURL(base + '/'), page.locator('button[type=submit]').click()]);
    const panel = page.locator('#care-panel');
    await page.screenshot({path:output + '/home.png'});
    await ({single, help, offline, cards, ...require('./browser_nox_follow.cjs'), ...require('./browser_nox_commands.cjs'), ...require('./browser_nox_explain.cjs'), ...require('./browser_nox_source.cjs'), ...require('./browser_nox_handsfree.cjs'), ...require('./browser_nox_annotate.cjs'), ...require('./browser_nox_practice.cjs')})[process.argv[2]](page, owl, panel);
    assert.equal(await page.evaluate(() => window.micStarts), 0);
    assert.equal(await page.getByRole('button',{name:/^Open Nox:/,includeHidden:true}).count(),
      process.argv[2] === 'stopTracks' ? 0 : 1);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
