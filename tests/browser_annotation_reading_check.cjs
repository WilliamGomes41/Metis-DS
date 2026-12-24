const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');

(async () => {
  const base = process.env.METIS_BROWSER_BASE;
  const output = process.env.METIS_BROWSER_OUTPUT;
  const manifest = await (await fetch(base + '/browser-manifest')).json();
  const browser = await chromium.launch({executablePath: process.env.METIS_BROWSER_EXECUTABLE, headless: true});
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 900}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(base + '/login');
    await page.locator('[name=username]').fill(manifest.username);
    await page.locator('[name=password]').fill(manifest.password);
    await Promise.all([page.waitForURL(url => url.pathname !== '/login'), page.locator('button[type=submit]').click()]);
    await page.goto(base + '/annotations?document=' + manifest.snapshot);

    const pane = page.locator('.annotation-document');
    const toolbar = pane.locator('.annotation-document-tools');
    const pages = page.locator('#annotation-page-nav');
    const blocks = pane.locator('[data-source-block]');
    const next = pane.getByRole('button', {name: 'Verder lezen'});
    // An empty card asks for a question; reading must never fill it with an old selection.
    const emptyCard = page.locator('#annotation-simple-heading', {hasText: 'Kies eerst een centrale vraag'});
    const toc = pane.locator('details.annotation-toc');
    const browserScroll = () => page.evaluate(() => window.scrollY);

    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await require('./browser_annotation_tasks.cjs').reviewGuideline(page);
    await emptyCard.waitFor();
    assert.equal(await page.locator('#annotation-offer, #annotation-take-offer').count(), 0, 'Metis does not propose a statement');
    assert.ok(manifest.blocks.length > 72, 'source must need several windows');
    assert.ok(await blocks.count() >= 20, 'an early heading must not leave the reader with a tiny window');
    assert.ok(await blocks.count() <= 24, 'reads stay bounded');
    assert.equal(await pages.inputValue(), 'source-page-1');
    const first = blocks.first();
    await first.evaluate(node => {
      node.focus({preventScroll: true});
      const range = document.createRange();
      range.selectNodeContents(node);
      window.getSelection().addRange(range);
    });
    await page.keyboard.press('PageDown');
    assert.equal(await emptyCard.isVisible(), true, 'reading keys must not capture an old selection');
    await page.evaluate(() => window.getSelection().removeAllRanges());
    await toc.locator('summary').click();
    const before = await browserScroll();
    while (await blocks.count() < manifest.blocks.length) {
      const request = page.waitForResponse(response => new URL(response.url()).pathname === '/annotations/source-window');
      await next.click();
      assert.equal((await request).status(), 200);
      await page.waitForFunction(() => !document.getElementById('annotation-source-after').disabled);
      assert.equal(await toc.count(), 1);
      assert.equal(await toc.evaluate(element => element.open), true, 'continuation preserves the open PDF contents');
      assert.equal(await emptyCard.isVisible(), true);
      assert.equal(await browserScroll(), before);
    }
    assert.equal(await next.isVisible(), false);
    assert.deepEqual(await blocks.evaluateAll(nodes => nodes.map(node => node.dataset.sourceBlock)), manifest.blocks);
    await toc.locator('summary').evaluate(node => {
      const reader = node.closest('.annotation-document');
      reader.scrollTop += node.getBoundingClientRect().top -
        reader.querySelector('.annotation-document-tools').getBoundingClientRect().bottom - 10;
    });
    await page.screenshot({path: output + '/annotation-reader-contents.png'});

    await pages.selectOption('source-page-3');
    await page.waitForFunction(() => document.getElementById('annotation-page-nav').value === 'source-page-3');
    await pane.evaluate(element => {
      const page = element.querySelector('[aria-label="Pagina 5"]');
      const top = element.querySelector('.annotation-document-tools').getBoundingClientRect().bottom;
      element.scrollTop += page.getBoundingClientRect().top - top + 8;
    });
    await page.waitForFunction(() => document.getElementById('annotation-page-nav').value === 'source-page-5');
    assert.equal(await browserScroll(), before);
    assert.ok((await toolbar.boundingBox()).y >= 0);
    assert.equal(await emptyCard.isVisible(), true);
    await page.screenshot({path: output + '/annotation-reader-desktop.png'});

    await pane.evaluate(element => {element.scrollTop = element.scrollHeight;});
    const box = await toolbar.boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height + 30);
    await page.mouse.wheel(0, 900);
    await page.waitForFunction(() => document.getElementById('annotation-page-nav').value === 'source-page-6');
    assert.equal(await browserScroll(), before);

    await page.setViewportSize({width: 390, height: 844});
    await pages.selectOption('source-page-4');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    const search = await toolbar.getByRole('searchbox').boundingBox();
    const mobileToolbar = await toolbar.boundingBox();
    assert.ok(search.x + search.width <= mobileToolbar.x + mobileToolbar.width);
    assert.equal(await emptyCard.isVisible(), true);
    await page.screenshot({path: output + '/annotation-reader-mobile.png', fullPage: true});

    await page.setViewportSize({width: 1440, height: 900});
    await page.goto(base + '/annotations?document=' + manifest.snapshot);
    await next.click();
    await pane.getByRole('heading', {name: 'Samenvatting', exact: true}).waitFor();
    assert.equal(await toc.evaluate(element => element.open), false);

    const windowReads = [];
    page.on('request', request => {
      const url = new URL(request.url());
      if (url.pathname === '/annotations/source-window')
        windowReads.push(url.searchParams.has('before') ? 'before' : 'after');
    });
    for (const anchor of [manifest.early_anchor, manifest.blocks.at(-1)]) {
      await page.goto(base + '/annotations?document=' + manifest.snapshot + '&block=' + anchor);
      const original = await blocks.evaluateAll(nodes => nodes.map(node => node.dataset.sourceBlock));
      const start = manifest.blocks.indexOf(original[0]);
      assert.ok(start > 0);
      const previousWindow = page.waitForResponse(response => new URL(response.url()).pathname === '/annotations/source-window');
      windowReads.length = 0;
      await pane.getByRole('button', {name: 'Vorige tekst laden'}).click();
      assert.equal((await previousWindow).status(), 200);
      await page.waitForFunction(() => !document.getElementById('annotation-source-before').disabled);
      // Let the scroll that keeps the reading position fire before checking what was loaded.
      await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))));
      assert.deepEqual(windowReads, ['before'], 'loading earlier text does not also load later text');
      const combined = await blocks.evaluateAll(nodes => nodes.map(node => node.dataset.sourceBlock));
      assert.deepEqual(combined, manifest.blocks.slice(Math.max(0, start - 24), start + original.length));
    }
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
