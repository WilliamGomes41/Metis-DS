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
  await Promise.all([page.waitForURL(url => url.pathname !== '/login'), page.locator('button[type=submit]').click()]);
  const state = async () => (await page.request.get(base + '/browser-graph-state')).json();
  async function proof(stage, width) {
    await page.evaluate(() => scrollTo(0, 0));
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, stage);
    assert.equal(await page.locator('form form').count(), 0);
    await page.screenshot({path: `${process.env.METIS_BROWSER_OUTPUT}/${stage}-${width}.png`, fullPage: true});
  }
  for (const [index, width] of [1440, 390].entries()) {
    const d = m.documents[index];
    await page.setViewportSize({width, height: 1000});
    const before = await state();
    await page.goto(base + '/review/decision-graph?' + new URLSearchParams({document: d.snapshot_id}));
    assert.equal(await page.locator('[name=node_mode], [name=action][value=graph]').count(), 0);
    assert.equal(await page.locator('[name=action][value=confirm]').count(), 1);
    await proof('review-graph', width);
    // An annotated tree's routes are corrected in its annotation; review records them as annotated.
    assert.equal(await page.getByRole('link', {name: 'Annotatie bekijken of aanpassen', exact: true}).count(), 1);
    assert.deepEqual(await state(), before, 'Graph GETs must not write');
    const form = page.locator('form[action="/review/decision-graph"]').filter({has: page.locator('[name=action][value=bind_annotation]')});
    assert.equal(await form.count(), 1);
    await form.locator('[name=reason]').fill('Verbindingen en bronbewijs gecontroleerd.');
    await proof('review-graph-bind', width);
    await form.locator('[name=action][value=bind_annotation]').focus();
    await Promise.all([page.waitForNavigation({waitUntil: 'domcontentloaded'}), page.keyboard.press('Enter')]);
    assert.equal(new URL(page.url()).pathname, '/review/decision-graph');
    const saved = await state();
    assert.notEqual(saved[index].revision, before[index].revision);
    assert.ok(saved[index].source_unchanged && saved[index].candidate_sources_unchanged);
    const edge = saved[index].graph.edges[0];
    assert.deepEqual([edge.from, edge.to].sort(), [...d.ids].sort());
    assert.deepEqual(edge.evidence_ids, [d.evidence]);
    assert.equal(saved[index].reviews.length, 0, 'Recording routes does not approve interpretation');
    assert.deepEqual(saved[1-index], before[1-index]);
    await page.reload();
    assert.deepEqual(await state(), saved);
    assert.equal(await page.locator('[name=node_mode], [name=action][value=graph]').count(), 0);
    assert.equal(await page.locator('[name=action][value=confirm]').count(), 1);
    await proof('review-graph-saved', width);
    assert.deepEqual(await state(), saved);
    const classification = page.locator('details').filter({has: page.locator('[name=confirmed_object_type]')}).first();
    await classification.locator('summary').click();
    await classification.locator('select').selectOption('path');
    await classification.locator('[name=reason]').fill('Deze passage beschrijft de route.');
    await proof('review-passage-type', width);
    await Promise.all([page.waitForNavigation(), classification.getByRole('button').click()]);
    assert.match(await page.locator('body').innerText(), /Bevestigd type · Pad/);
    const changed = await state();
    assert.notEqual(changed[index].revision, saved[index].revision);
    assert.ok(changed[index].source_unchanged && changed[index].candidate_sources_unchanged);
    assert.deepEqual(changed[1-index], saved[1-index]);
    console.log('Annotated routes and judgement separated over unchanged source', width, 'PASSED');
  }
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
