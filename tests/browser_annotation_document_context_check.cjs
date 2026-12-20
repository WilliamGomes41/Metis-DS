// MET-308. Keep the real editor, search, HTTP handlers and PostgreSQL. Only
// delay one response and fail the first setting request at the browser boundary.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const {withBrowserEvidence} = require('./browser_evidence.cjs');
const tasks = require('./browser_annotation_tasks.cjs');

const base = process.env.METIS_BROWSER_BASE, output = process.env.METIS_BROWSER_OUTPUT;
const source = {
  population: 'Deze richtlijn geldt voor patiënten m.u.v. kinderen.',
  scope: 'Deze richtlijn geldt in verpleeghuizen en in de thuiszorg.',
  exception: 'De richtlijn geldt niet bij acute brandwonden.',
};
const core = 'Controleer de huid dagelijks.';

async function openGuideline(page) {
  const account = await (await fetch(base + '/browser-manifest')).json();
  await page.goto(base + '/login');
  await page.locator('[name=username]').fill(account.username);
  await page.locator('[name=password]').fill(account.password);
  await page.locator('button[type=submit]').click();
  await page.waitForURL(url => url.pathname !== '/login');
  await page.goto(base + '/ingest');
  const html = '<html><body><h1>Huidzorg</h1><h2>Doelgroep</h2><p>' + source.population +
    '</p><h2>Setting</h2><p>' + source.scope + '</p><h2>Afbakening</h2><p>' +
    source.exception + '</p><h2>Aanbevelingen</h2><p>' + core + '</p></body></html>';
  await page.locator('[name=file]').setInputFiles({
    name: 'richtlijn.html', mimeType: 'text/html', buffer: Buffer.from(html),
  });
  const metadata = {title: 'Huidzorg', version: '1', date: '2026-12-03', family: 'test'};
  for (const [field, value] of Object.entries(metadata)) await page.locator('[name=' + field + ']').fill(value);
  await page.locator('[name=class_]').selectOption('richtlijn');
  await page.locator('[name=review_option][value=uploader_sole]').check();
  await page.locator('#ingest-submit').click();
  await page.waitForURL(url => url.pathname === '/annotations');
  const document = new URL(page.url()).searchParams.get('document');
  await page.getByRole('button', {name: 'Bron openen voor annotatie', exact: true}).click();
  await page.getByRole('button', {name: 'Bevestig en ga annoteren', exact: true}).click();
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  return document;
}

async function exercise({newContext}) {
  const context = await newContext({viewport: {width: 1440, height: 1900}}, true);
  const page = await context.newPage(), errors = [], calls = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (request.method() === 'POST' && ['/annotations/suggest', '/annotations/application-proposal'].includes(path))
      calls.push(path);
  });
  let release;
  const delayed = new Promise(resolve => { release = resolve; });
  await page.route('**/annotations/document-context/search', async route => {
    const {role} = route.request().postDataJSON();
    calls.push(role);
    if (role === 'scope' && calls.filter(r => r === role).length === 1)
      return route.fulfill({status: 503, json: {}});
    if (role === 'population') {
      const response = await route.fetch();
      await delayed;
      return route.fulfill({response});
    }
    await route.continue();
  });
  const sid = await openGuideline(page);
  const read = path => page.evaluate(async url => {
    const response = await fetch(url);
    if (!response.ok) throw Error('Read failed ' + response.status);
    return response.json();
  }, '/annotations/' + path + '?document=' + encodeURIComponent(sid));
  const field = role => page.locator('[data-document-field=' + role + ']');
  const block = quote => page.locator('[data-source-block]').filter({hasText: quote});
  const summary = page.locator('#annotation-document-context summary');
  const saved = role => field(role).locator('[data-document-saved]').filter({hasText: source[role]});
  const shot = name => page.screenshot({path: output + '/document-' + name + '.png', fullPage: true});

  await summary.click();
  await page.locator('#annotation-document-search:enabled').waitFor();
  assert.deepEqual(calls, [], 'Opening a guideline and its context must not start any model task');
  try {
    await page.locator('#annotation-document-search').click();
    await field('exception').getByText(source.exception, {exact: true}).waitFor();
    await field('scope').getByRole('status').filter({hasText: 'Zoeken mislukt'}).waitFor();
    assert.deepEqual([...calls].sort(), ['exception', 'population', 'scope']);
    assert.equal(await field('population').locator('[data-document-accept]').count(), 0);
    await shot('independent');
    await field('exception').locator('[data-document-accept]').click();
    await saved('exception').waitFor();
    await field('scope').getByRole('button', {name: /Setting opnieuw zoeken/i}).click();
    await field('scope').getByText(source.scope, {exact: true}).waitFor();
    assert.deepEqual(calls.slice(3), ['scope'], 'Retry only the failed field');
    await field('scope').locator('[data-document-decline]').click();
    assert.equal((await read('document-context')).fields.scope.ranges.length, 0);
  } finally {
    release();
  }
  await field('population').getByText(source.population, {exact: true}).waitFor();
  await field('population').locator('[data-document-accept]').click();
  await saved('population').waitFor();
  await page.locator('#annotation-document-select').click();
  await tasks.selectText(page, block(source.scope), source.scope);
  await page.locator('#annotation-selection-menu [data-document-add=scope]').click();
  await saved('scope').waitFor();
  const confirmed = (await read('document-context')).fields;
  for (const [role, text] of Object.entries(source)) {
    assert.equal(confirmed[role].revision, 1);
    const anchor = confirmed[role].ranges[0];
    assert.deepEqual([anchor.block_id, anchor.start, anchor.end, anchor.quote],
      [await block(text).getAttribute('data-source-block'), 0, text.length, text]);
  }
  assert.deepEqual((await read('api')).entries, [], 'A document selection must not create even a draft card');
  assert.equal(calls.length, 4, 'Document edits must not run broad suggestion requests');
  await page.reload();
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  await page.locator('#annotation-question').selectOption('recommendation');
  await summary.click();
  for (const role of Object.keys(source)) await saved(role).waitFor();
  await page.setViewportSize({width: 390, height: 844});
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await shot('mobile');
  await page.setViewportSize({width: 1440, height: 1900});
  await summary.click();

  await tasks.addAs(page, block(core), core, 'core');
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  const row = role => page.locator('#annotation-simple-rows dd[data-row=' + role + ']');
  for (const [role, text] of Object.entries(source)) {
    await row(role).getByText(text, {exact: true}).waitFor();
  }
  await shot('card');
  assert.deepEqual((await read('api')).entries[0].ranges.map(r => r.role), ['core']);
  await row('scope').locator('[data-document-link=decline]').click();
  await row('population').locator('[data-document-link=accept]').click();
  await row('exception').locator('[data-document-link=accept]').click();
  await page.locator('#annotation-ready:enabled').click();
  const card = page.locator('#annotation-saved-list li').filter({hasText: core});
  await card.getByText('Opgeslagen', {exact: true}).waitFor();
  await page.reload();
  await card.getByRole('link').click();
  for (const role of ['population', 'exception']) {
    const linked = row(role).locator('.annotation-line:not(.annotation-proposal)');
    await linked.getByText(source[role], {exact: true}).waitFor();
    await linked.getByRole('link', {name: /Richtlijn .* versie 1/}).waitFor();
  }
  await row('scope').getByRole('button', {name: /Afwijzing ongedaan maken/}).waitFor();
  assert.equal(await row('scope').getByText(source.scope, {exact: true}).count(), 0);
  const [stored] = (await read('api')).entries;
  assert.equal(stored.status, 'ready');
  assert.deepEqual(stored.ranges.map(r => r.role).sort(), ['core', 'exception', 'population']);
  assert.deepEqual((await read('document-context')).fields, confirmed, 'A local decision never mutates document context');

  // A new manual document passage wins over a pending search. The card still
  // refers to its previously accepted version, even if a different one exists.
  await row('population').getByRole('link', {name: /Richtlijn .* versie 1/}).click();
  await page.waitForFunction(quote => [...(CSS.highlights.get('annotation-origin') || [])]
    .some(range => range.toString() === quote), source.population);
  assert(await block(source.population).evaluate(node => node === document.activeElement));
  assert.equal(await page.evaluate(() => getSelection().toString()), '', 'Viewing the source must not start a new draft');
  await summary.click();
  await saved('population').getByRole('button').click();
  const search = field('population').locator('[data-document-search]:enabled');
  await search.waitFor();
  let finish;
  const hold = new Promise(resolve => { finish = resolve; });
  const path = '**/annotations/document-context/search';
  await page.route(path, async route => {
    const response = await route.fetch();
    await hold;
    await route.fulfill({response});
  }, {times: 1});
  const manual = 'patiënten m.u.v. kinderen';
  const started = page.waitForRequest(path);
  try {
    await search.click();
    assert.equal((await started).postDataJSON().role, 'population');
    await page.locator('#annotation-document-select').click();
    await tasks.selectText(page, block(source.population), manual);
    await page.locator('#annotation-selection-menu [data-document-add=population]').click();
    await field('population').locator('[data-document-saved]').filter({hasText: manual}).waitFor();
  } finally {
    finish();
  }
  await page.unrouteAll({behavior: 'wait'});
  const fields = (await read('document-context')).fields;
  assert.deepEqual(fields.population.ranges.map(r => r.quote), [manual]);
  assert.equal(await field('population').locator('[data-document-accept]').count(), 0);
  assert.deepEqual((await read('api')).entries, [stored], 'Editing a document field never rewrites another version');
  assert.deepEqual(errors, []);
}

withBrowserEvidence(chromium, {
  base, output, label: 'document-context',
  launchOptions: {executablePath: process.env.METIS_BROWSER_EXECUTABLE, headless: true},
}, exercise).catch(error => { console.error(error); process.exit(1); });
