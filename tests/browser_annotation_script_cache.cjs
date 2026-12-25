const assert = require('node:assert/strict');
const { chromium } = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');

async function openNewDocument(page, base, title, source, renameHeading) {
  await page.goto(base + '/ingest');
  await page.locator('[name=file]').setInputFiles({
    name: title + '.html', mimeType: 'text/html',
    buffer: Buffer.from(source || '<h1>' + title + '</h1><p>Beoordeel de huid.</p>'),
  });
  await page.locator('[name=title]').fill(title);
  await page.locator('[name=version]').fill('1');
  await page.locator('[name=date]').fill('2026-11-29');
  await page.locator('[name=class_]').selectOption('richtlijn');
  await page.locator('[name=family]').fill(title);
  await page.locator('[name=review_option][value=uploader_sole]').check();
  await page.locator('#ingest-submit').click();
  await page.getByRole('button', {name: 'Bron openen voor annotatie', exact: true}).click();
  if(renameHeading) await page.getByLabel('Kop '+renameHeading.number,{exact:true}).fill(renameHeading.title);
  await page.getByRole('button', {name: 'Bevestig en ga annoteren', exact: true}).click();
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  // Measure the initial navigation before confirming the guideline reloads the editor.
  const initial = await page.evaluate(() => ({
    document: new URL(location.href).searchParams.get('document'),
    scripts: performance.getEntriesByType('resource')
      .filter(entry => new URL(entry.name).pathname.startsWith('/annotations/assets/'))
      .map(entry => ({url: entry.name, transfer: entry.transferSize, bytes: entry.decodedBodySize}))
      .sort((a, b) => a.url.localeCompare(b.url)),
  }));
  await require('./browser_annotation_tasks.cjs').reviewGuideline(page);
  return initial;
}

async function checkColdModules(browser, page, base, first) {
  const client = await browser.newContext({storageState: await page.context().storageState()});
  try {
    const probe = await client.newPage();
    const modules = first.scripts.map(script => new URL(script.url).pathname);
    const requests = [];
    probe.on('request', request => {
      const path = new URL(request.url()).pathname;
      if (path.startsWith('/annotations/assets/')) requests.push(path);
    });
    const formation = await probe.goto(base + '/source-selection?selected_document=' + first.document);
    const entry = probe.locator('[data-source-document="' + first.document + '"]').getByRole('link', {name:'Annoteren', exact:true});
    const editorUrl = await entry.getAttribute('href');
    assert.ok(!(await formation.headerValue('link') || '').includes('/annotations/assets/'));
    assert.deepEqual(requests, []);

    let release;
    const gate = new Promise(resolve => { release = resolve; });
    await probe.route('**/annotations/assets/**/editor.js', async route => {
      const response = await route.fetch();
      await gate;
      await route.fulfill({response});
    });
    const bindingPath = modules.find(path => path.endsWith('/binding.mjs'));
    const binding = probe.waitForResponse(response => new URL(response.url()).pathname === bindingPath, {timeout: 10000});
    const editor = await probe.goto(new URL(editorUrl, base).href, {waitUntil:'commit'});
    try {
      // Chromium must fetch the authenticated dependency while the main module is still unavailable.
      assert.equal((await binding).status(), 200);
    } finally {
      release();
      await probe.waitForLoadState('domcontentloaded');
    }
    await probe.locator('#annotation-editor-inputs:enabled').waitFor();
    assert.deepEqual(requests.sort(), modules.slice().sort());
    const links = (await editor.headerValue('link')).split(',').map(link => link.trim()).sort();
    assert.deepEqual(links, modules.map(path => `<${path}>; rel=modulepreload; as=script`).sort());
  } finally {
    await client.close();
  }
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
    const sections = Array.from({length: 65}, (_, index) =>
      `<h2>Hoofdstuk ${index + 1}</h2><p>Lees passage ${index + 1} met zorg.</p>`).join('');
    const renamed = {number:65, title:'Klinische kenmerken'};
    const second = await openNewDocument(page, base, 'Tweede bron', '<html><body>' + sections + '</body></html>', renamed);
    const offers = [];
    page.on('request', request => {
      if (new URL(request.url()).pathname === '/annotations/passage-offer') offers.push(request.url());
    });
    const opened=await page.reload();
    assert.ok(!(await opened.text()).includes('Lees passage 65 met zorg.'),
      'the initial response does not carry the full text in hidden state');
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    const last = page.locator('[data-source-block]').filter({hasText: 'Lees passage 65 met zorg.'});
    assert.equal(await last.count(), 0, 'a distant section is not transported and mounted on opening');
    const contents = page.getByRole('navigation', {name: 'Inhoudsopgave', exact: true});
    await page.setViewportSize({width:1440, height:900});
    assert.equal(Math.round((await contents.locator('li[data-contents-top] a').first().boundingBox()).width), 46);
    assert.ok(await contents.locator('ul').evaluate(list => list.scrollHeight > list.clientHeight));
    await page.setViewportSize({width:390, height:900});
    const lateHeading = contents.getByRole('link', {name: '65 ' + renamed.title, exact: true});
    await lateHeading.focus();
    const address = await lateHeading.evaluate(link=>link.href);
    const headingId = new URL(address).searchParams.get('block');
    assert.ok(headingId, 'the confirmed navigation link has a directly requestable source address');
    const original = page.locator('[data-source-block]').filter({hasText:/^Hoofdstuk 65$/});
    assert.equal(await original.count(),0);
    await lateHeading.click();
    await last.waitFor({state: 'visible'});
    assert.equal(await original.getAttribute('id'),headingId, 'the renamed navigation label opens the original heading');
    await page.waitForFunction(id=>document.activeElement.id===id,headingId);
    assert.equal(page.url(),address);
    await page.goBack();
    await page.locator('[data-source-block]').filter({hasText:'Lees passage 1 met zorg.'}).waitFor();
    await page.goForward();
    await last.waitFor({state:'visible'});
    const anchor = await last.getAttribute('data-source-block');
    const saved=page.waitForResponse(response=>new URL(response.url()).pathname==='/annotations/api'
      && response.request().method()==='POST' && response.ok());
    await page.locator('#annotation-question').locator('input[value=recommendation]').click();
    await last.focus();
    await page.keyboard.press('Home');
    await page.keyboard.press('Shift+ArrowRight');
    await page.getByRole('button', {name: 'Toevoegen als uitspraak', exact: true}).waitFor();
    assert.equal(await page.evaluate(() => getSelection().toString()), 'L');
    await saved;
    assert.deepEqual(offers, [], 'opening and saving never ask Metis for a statement');
    await page.goto(base + '/annotations?' + new URLSearchParams({document:second.document, block:anchor}));
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    assert.equal(await last.getAttribute('data-source-block'), anchor);
    assert.equal(await page.locator('[data-source-block]').filter({hasText:'Lees passage 1 met zorg.'}).count(), 0);

    const results=page.locator('#annotation-search-results');
    await page.getByRole('searchbox', {name:'Zoek in brontekst'}).fill('Lees passage 1 met zorg.');
    await page.getByRole('button', {name:'Zoeken', exact:true}).click();
    await results.getByRole('link').click();
    await page.locator('[data-source-block]').filter({hasText:'Lees passage 1 met zorg.'}).waitFor();
    await page.getByRole('button', {name:'Verder lezen', exact:true}).click();
    await page.locator('[data-source-block]').filter({hasText:'Lees passage 2 met zorg.'}).waitFor();
    await page.screenshot({path: process.env.METIS_BROWSER_OUTPUT + '/cache-mobile.png'});
    await page.getByRole('button',{name:'Annoteren afronden en controleren',exact:true}).click();
    await require('./browser_finish_route.cjs').checkSourcePanel(page);
    await page.getByRole('heading',{name:'Geselecteerde kennisobjecten',exact:true}).waitFor();
    let releaseCoverage, releaseCards;
    const pending=[];
    for(const [routeName,hold] of [['section-coverage',resolve=>releaseCoverage=resolve],
                                   ['saved-cards',resolve=>releaseCards=resolve]]) {
      pending.push(page.waitForRequest(request=>new URL(request.url()).pathname==='/annotations/'+routeName));
      await page.route('**/annotations/'+routeName+'?**',async route=>{
        await new Promise(hold);
        await route.continue().catch(()=>{});
      },{times:1});
    }
    const editor=await page.goto(base+'/annotations?'+new URLSearchParams({document:second.document,view:'source',block:anchor}));
    assert.ok(!(await editor.text()).includes('data-section-status="'));
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await Promise.all(pending);
    await page.locator('#annotation-question').locator('input[value=recommendation]').click();
    await last.focus(); await page.keyboard.press('Home'); await page.keyboard.press('Shift+ArrowRight');
    await page.getByRole('button',{name:'Toevoegen als uitspraak',exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>getSelection().toString()),'L',
      'the correct late passage is selectable while both open-round section checks and saved cards are unavailable');
    releaseCoverage(); releaseCards();
    await page.getByRole('button', {name:'Titels in de inhoudsopgave', exact:true}).click();
    await page.getByRole('button',{name:'Dekking hele richtlijn controleren',exact:true}).waitFor();
    assert.ok(first.document && second.document && first.document !== second.document);
    assert.equal(first.scripts.length, 3);
    assert.ok(first.scripts.some(s => s.url.endsWith('/sharing.mjs')));
    assert.deepEqual(first.scripts.map(s => s.url), second.scripts.map(s => s.url));
    assert.ok(first.scripts.every(s => s.transfer > 0 && s.bytes > 0));
    assert.ok(second.scripts.every(s => s.transfer === 0 && s.bytes > 0));
    await checkColdModules(browser, page, base, first);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
