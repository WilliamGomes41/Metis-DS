const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const {selectText} = require('./browser_annotation_tasks.cjs');

(async () => {
  const base = process.env.METIS_BROWSER_BASE;
  const output = process.env.METIS_BROWSER_OUTPUT;
  const manifest = await (await fetch(base + '/browser-manifest')).json();
  const browser = await chromium.launch({executablePath: process.env.METIS_BROWSER_EXECUTABLE});
  try {
    const context = await browser.newContext({viewport: {width: 1440, height: 1000}});
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(base + '/login');
    await page.locator('[name=username]').fill(manifest.username);
    await page.locator('[name=password]').fill(manifest.password);
    await Promise.all([page.waitForURL(url => url.pathname !== '/login'), page.locator('button[type=submit]').click()]);

    const workspace = base + '/annotations?document=' + manifest.snapshot_id;
    await page.goto(workspace + '&overview=true');
    await page.getByRole('button', {name: 'Bevestig en ga annoteren'}).click();
    const done = page.getByRole('button', {name: 'Annoteren afronden en controleren'});
    const final = page.getByRole('button', {name: 'Ga door met bouwen'});
    const toc = page.getByRole('navigation', {name: 'Inhoudsopgave'});
    const panelHeading = page.getByRole('heading', {name: 'Geselecteerde kennisobjecten', exact: true});
    await done.waitFor();
    assert.equal(await done.count(), 1);
    assert.ok(await done.evaluate(button => Boolean(button.closest('aside').querySelector('#annotation-saved + #annotation-document-check-host'))));
    assert.equal(await page.getByRole('link', {name: 'Bronselectie beëindigen en document controleren'}).count(), 0);
    assert.equal(await final.count(), 0);
    const previousSourceWidth = (await page.locator('.annotation-document').boundingBox()).width;
    await done.click();
    await require('./browser_finish_route.cjs').checkSourcePanel(page);
    await panelHeading.waitFor();
    await page.locator('#annotation-document-check-sidebar:not([hidden])').waitFor();
    for (const width of [1440, 1081, 1080]) {
      await page.setViewportSize({width, height: 1000});
      const geometry = await page.locator('.annotation-workplace').evaluate(node => ({
        columns: getComputedStyle(node).gridTemplateColumns.split(' ').length,
        source: node.querySelector('.annotation-document').getBoundingClientRect().width,
      }));
      assert.equal(geometry.columns, width >= 1081 ? 2 : 1);
      assert.ok(geometry.source > 450);
      if (width === 1440) assert.ok(geometry.source > previousSourceWidth);
    }
    await page.setViewportSize({width: 1440, height: 1000});
    assert.equal(await page.locator('#annotation-controls').isVisible(), false);
    assert.ok(await page.locator('[data-document-check-build] [data-resume-annotations]:not(.btn-secondary)').isVisible());
    const selection = page.locator('#annotation-saved-list details');
    await selection.first().waitFor();
    assert.equal(await selection.count(), 1);
    assert.equal(await selection.first().evaluate(node => node.open), false);
    assert.equal(await page.locator('.annotation-workplace').evaluate(node => node.getAnimations({subtree:true}).length), 0);
    await page.waitForFunction(() => document.activeElement.id === 'annotation-document-check-title');
    assert.equal(new URL(page.url()).pathname, '/annotations');
    // A second tab saves while Documentcontrole is opening on the original card.
    const card = workspace + '&annotation=' + manifest.saved_command.annotation_id;
    const openCheck = page.getByRole('link', {name: 'Open selectieoverzicht', exact: true});
    const editorReady = () => page.locator('#annotation-editor-inputs:enabled').waitFor({state:'attached'});
    async function openInteractiveCard() {
      await page.goto(card);
      // The server link works before card validation, but only the editor
      // handles a click through the refresh and finish flow tested here.
      await editorReady();
      await openCheck.waitFor();
    }
    await openInteractiveCard();
    assert.equal(await panelHeading.count(), 0);
    const other = await page.context().newPage();
    await other.goto(card);
    async function saveFromOtherTab(status) {
      return other.evaluate(async ({command, status}) => {
        const state = await (await fetch('/annotations/api?document=' + command.snapshot_id)).json();
        const entry = state.entries.find(row => row.annotation_id === command.annotation_id);
        const response = await fetch('/annotations/api', {method:'POST', headers:{'Content-Type':'application/json'},
          body:JSON.stringify({...command, command_id:crypto.randomUUID(), expected_generation:state.generation,
            expected_revision:entry.revision, selection:{...command.selection, status}})});
        return response.status;
      }, {command: manifest.saved_command, status});
    }
    let checkRequests = 0;
    const sourceWork=url=>url.pathname==='/annotations/api' && url.searchParams.get('source_work')==='true';
    await page.route(sourceWork, async route => {
      if(++checkRequests === 1) assert.equal(await saveFromOtherTab('draft'), 200);
      await route.continue();
    });
    await openCheck.click();
    const currentCheck = page.getByRole('link', {name:'Open de actuele selectie'});
    await currentCheck.waitFor();
    assert.equal(checkRequests, 2);
    assert.equal(page.url(), card);
    assert.equal(await final.count(), 0);
    assert.equal(await page.locator('#annotation-editor-inputs').isEnabled(), true);
    await other.goto(workspace+'&overview=true');
    const finding=other.locator('[id^="finding-"]').first();
    await finding.waitFor();
    const findingId=await finding.getAttribute('id');
    await finding.click();
    await other.locator('.annotation-document #annotation-controls[data-card-open]').waitFor();
    assert.equal(new URL(other.url()).searchParams.get('overview'), 'true');
    await other.getByRole('link',{name:'Sluit kaart',exact:true}).click();
    await other.waitForURL(url=>url.searchParams.get('overview')==='true' && !url.searchParams.has('annotation'));
    await other.waitForFunction(id=>document.activeElement?.id===id,findingId);
    assert.equal(await other.locator('#annotation-controls').isVisible(), false);
    assert.equal(await saveFromOtherTab('ready'), 200);
    await other.close();
    await page.unroute(sourceWork);
    await currentCheck.click();
    await require('./browser_finish_route.cjs').checkSourcePanel(page);
    await panelHeading.waitFor();
    await openInteractiveCard();
    await openCheck.click();
    await require('./browser_finish_route.cjs').checkSourcePanel(page,manifest.saved_command.annotation_id);
    await page.waitForFunction(() => document.activeElement.id === 'annotation-document-check-title');
    // The fragment can focus the heading before the coverage handler is installed.
    // A native form submission would redirect to an overview without the card.
    await editorReady();
    assert.equal(new URL(page.url()).searchParams.get('annotation'), manifest.saved_command.annotation_id);
    const markFull = toc.getByRole('button', {name: 'Dekking hele richtlijn controleren', exact: true});
    await markFull.click();
    await toc.locator('[data-section-status="open"]').first().waitFor();
    assert.equal(new URL(page.url()).searchParams.get('annotation'), manifest.saved_command.annotation_id);
    await page.getByRole('link', {name: 'Diagnostiek', exact: true}).last().click();
    assert.ok(new URL(page.url()).hash);
    await page.waitForFunction(() => !document.querySelector('[data-confirmed-document-build]'));
    await page.evaluate(() => window.scrollTo({top:0, behavior:'instant'}));
    await page.screenshot({path: output + '/document-check-open.png', fullPage: true});
    // The server-rendered link must keep the source position while editor setup is waiting.
    const cardBasis = /\/annotations\/card-basis(?:\?|$)/;
    const {promise: paused, resolve: release} = Promise.withResolvers();
    await page.route(cardBasis, async route => {
      await paused;
      await route.abort().catch(() => {});
    }, {times: 1});
    await Promise.all([
      page.waitForRequest(cardBasis, {timeout: 10000}),
      page.reload({waitUntil:'domcontentloaded'}),
    ]);
    await toc.locator('[data-section-status="open"]').first().waitFor();
    const back=page.getByRole('link',{name:'Terug naar annoteren',exact:true});
    const section=(await toc.getByRole('link',{name:'Diagnostiek',exact:true}).getAttribute('href')).split('#').pop();
    const navWrites=[];
    page.on('request',req=>{
      if(req.method()==='POST' && ['/annotations/api','/annotations/round','/annotations/finalize',
        '/annotations/coverage'].includes(new URL(req.url()).pathname)) navWrites.push(req.url());
    });
    try {
      // Observe the document commit before the editor can change the fragment.
      // The enabled editor and focused section below establish readiness.
      await Promise.all([
        page.waitForURL(url => url.pathname === '/annotations' &&
          url.searchParams.get('document') === manifest.snapshot_id &&
          url.searchParams.get('block') === section &&
          !url.searchParams.has('overview') && !url.searchParams.has('annotation'),
          {waitUntil:'commit'}),
        back.click(),
      ]);
    } finally {
      release();
    }
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    assert.equal(new URL(page.url()).searchParams.get('block'), section);
    assert.equal(await page.locator('.ko-route [aria-current=step]').textContent(),'Annoteren');
    assert.equal(await page.evaluate(()=>document.activeElement?.id),section);
    await page.goBack();
    await panelHeading.waitFor();
    await page.goForward();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await openCheck.click();
    await require('./browser_finish_route.cjs').checkSourcePanel(page);await panelHeading.waitFor();
    assert.equal(await page.locator('.ko-route [aria-current=step]').textContent(),'Selectie');
    assert.deepEqual(navWrites,[], 'a round is resumed, without starting a new round or build');
    assert.equal(await done.count(), 0);
    assert.equal(await page.locator('#annotation-editor-inputs').isEnabled(), true);
    await toc.getByRole('link', {name: 'Algemeen', exact: true}).click();
    assert.equal(await toc.getByRole('button', {name: /Markeer als nagekeken/}).count(), 0);
    assert.ok(await toc.locator('li[data-check-section-current] .annotation-section-finding').isVisible());
    await toc.getByRole('button',{name:/Nakijken in Annoteren.*Algemeen/}).click();
    await page.locator('[data-route=annotate]').waitFor();
    await toc.getByRole('button', {name: 'Markeer als nagekeken: Algemeen', exact: true}).click();
    await toc.locator('[data-section-status="checked"]').first().waitFor();
    assert.equal(await toc.getByRole('button', {name: /Markeer als nagekeken/}).count(), 1);
    await toc.getByRole('link', {name: /Diagnostiek$/}).click();
    await toc.getByRole('button', {name: 'Markeer als nagekeken: Diagnostiek', exact: true}).click();
    await toc.locator('[data-section-status=checked]').nth(1).waitFor();
    await openCheck.click();
    await require('./browser_finish_route.cjs').checkSourcePanel(page);
    await final.waitFor();
    assert.ok(await final.evaluate(button => button.closest('#annotation-document-check-sidebar')));

    await page.setViewportSize({width: 390, height: 844});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await toc.getByRole('link',{name:'Algemeen',exact:true}).click();
    await page.getByText('Overige begeleidende tekst.', {exact:true}).waitFor();
    await page.screenshot({path: output + '/document-check-ready-mobile.png', fullPage: true});
    await final.click();
    await page.waitForURL(url => url.pathname === '/annotations/build');
    assert.equal(new URL(page.url()).searchParams.get('document'), manifest.snapshot_id);

    await page.goto(base + '/annotations?document=' + manifest.without_headings);
    await page.getByText('Deze bron bevat geen koppen.', {exact: false}).waitFor();
    await page.getByRole('button', {name: 'Bevestig en ga annoteren'}).click();
    await require('./browser_annotation_tasks.cjs').reviewGuideline(page);
    await toc.getByRole('link', {name: 'Hele document', exact: true}).waitFor();
    await done.click();
    await require('./browser_finish_route.cjs').checkSourcePanel(page);
    await panelHeading.waitFor();
    await page.waitForFunction(() => document.activeElement.id === 'annotation-document-check-title');
    await page.waitForFunction(() => {
      const heading = document.activeElement;
      const box = heading.getBoundingClientRect();
      return heading.id === 'annotation-document-check-title' && box.top >= 0 && box.bottom <= innerHeight;
    });
    await page.locator('#annotation-editor-inputs:enabled').waitFor({state:'attached'});
    const passage = page.locator('.annotation-paragraph [data-source-block]').first();
    await selectText(page, passage, (await passage.textContent()).slice(0, 20));
    await page.locator('.annotation-document #annotation-controls[data-card-open]').waitFor();
    await page.getByRole('link', {name:'Sluit kaart', exact:true}).click();
    await page.locator('#annotation-controls').waitFor({state:'hidden'});
    await page.locator('#annotation-editor-inputs:enabled').waitFor({state:'attached'});
    assert.equal(await page.locator('#annotation-controls').isVisible(), false);
    assert.equal(new URL(page.url()).searchParams.get('overview'), 'true');
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
