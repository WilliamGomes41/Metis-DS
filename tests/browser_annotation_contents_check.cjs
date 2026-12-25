const assert = require('node:assert/strict');
const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const preference = 'metis-annotation-contents:annoteren';

(async () => {
  const base = process.env.METIS_BROWSER_BASE, output = process.env.METIS_BROWSER_OUTPUT;
  const manifest = await (await fetch(base + '/browser-manifest')).json();
  const browser = await chromium.launch({executablePath: process.env.METIS_BROWSER_EXECUTABLE, headless: true});
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 900}, colorScheme: 'light'});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(base + '/login');
    await page.locator('[name=username]').fill(manifest.username);
    await page.locator('[name=password]').fill(manifest.password);
    await Promise.all([page.waitForURL(url => url.pathname !== '/login'), page.locator('button[type=submit]').click()]);
    const workspace = base + '/annotations?document=' + manifest.snapshot;
    await page.goto(workspace);
    const numbers = page.locator('.annotation-confirm-contents-number');
    const levels = page.locator('.annotation-confirm-contents [name=level]');
    const confirm = page.getByRole('button', {name: 'Bevestig en ga annoteren'});
    const expected = ['1', '1.1', '1.2', '2', '3', '4', '5'];
    assert.deepEqual(await numbers.allTextContents(), expected);
    await levels.nth(2).selectOption('1');
    assert.deepEqual(await numbers.allTextContents(), ['1','1.1','2','3','4','5','6']);
    assert.equal(await numbers.nth(2).locator('..').evaluate(row => row.style.getPropertyValue('--heading-indent')), '0');
    await levels.nth(2).selectOption('2');
    assert.equal(Math.round((await numbers.first().boundingBox()).width), 48);
    await page.screenshot({path: output + '/contents-confirmation.png'});
    await confirm.click();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    const toc = page.locator('.annotation-contents');
    const toggle = toc.getByRole('button', {name: 'Titels in de inhoudsopgave'});
    const links = toc.locator('li[data-contents-top] a');
    const active = toc.locator('[aria-current=location]');
    const dims = async () => Promise.all(['.annotation-contents', '.annotation-document', '#annotation-controls'].map(
      async selector => (await page.locator(selector).boundingBox()).width));
    const near = (actual, values) => actual.forEach((value,i) =>
      assert.ok(Math.abs(value - values[i]) <= 2, JSON.stringify({actual, values})));
    const state = () => page.locator('html').getAttribute('data-annotation-contents');
    const sizes = [[1440, [56,863,377]], [1280,[56,752,328]], [1200,[56,696,304]], [1081,[56,577,304]]];
    for (const [width, columns] of sizes) {
      await page.setViewportSize({width,height:900});
      assert.equal(await state(), 'collapsed');
      near(await dims(), columns);
    }
    await page.setViewportSize({width:1920,height:900});
    near([(await page.locator('.annotation-page').first().boundingBox()).width], [890]);
    await page.setViewportSize({width:1440,height:900});
    near([(await page.locator('.annotation-page').first().boundingBox()).width], [861]);
    near([(await links.first().boundingBox()).width, (await links.first().boundingBox()).height,
          (await toggle.boundingBox()).width, (await toggle.boundingBox()).height], [46,44,44,44]);
    assert.equal(await toggle.getAttribute('aria-expanded'), 'false');
    assert.equal(await toggle.getAttribute('title'), 'Inhoudsopgave uitklappen');
    assert.match(await page.locator('.annotation-page').first().evaluate(node => getComputedStyle(node).maxWidth), /px$/);
    assert.deepEqual(await toc.locator('li:not([data-contents-top]) a:visible').allTextContents(), []);
    await page.keyboard.press('Tab');
    await links.first().focus();
    const ring = node => {
      const css = getComputedStyle(node);
      return [css.outlineWidth, css.outlineColor, css.outlineOffset];
    };
    assert.deepEqual(await links.first().evaluate(ring), ['3px', 'rgb(226, 49, 0)', '-3px']);
    await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    assert.deepEqual(await links.first().evaluate(ring), ['3px', 'rgb(255, 139, 114)', '-3px']);
    await page.evaluate(() => { document.documentElement.dataset.theme = 'light'; });
    await page.screenshot({path: output + '/contents-collapsed.png'});
    await links.nth(2).click();
    await page.waitForFunction(() => document.querySelector('.annotation-contents [aria-current=location] .annotation-contents-number')?.textContent === '3');

    await toggle.focus();
    await page.keyboard.press('Enter');
    assert.equal(await state(), 'expanded');
    assert.equal(await toggle.getAttribute('aria-expanded'), 'true');
    assert.equal(await toggle.evaluate(button => button === document.activeElement), true);
    near(await dims(), [244,676,376]);
    assert.deepEqual(await toc.locator('.annotation-contents-number').allTextContents(), expected);
    assert.equal(await page.evaluate(key => localStorage.getItem(key), preference), 'expanded');
    await toc.getByRole('link', {name:'1.2 Uitgangspunten', exact:true}).click();
    await page.waitForFunction(() => document.querySelector('.annotation-contents [aria-current=location] .annotation-contents-number')?.textContent === '1.2');
    await active.focus();
    await page.keyboard.press('Shift+Tab');
    await page.keyboard.press('Tab');
    assert.equal(await active.evaluate(node => node === document.activeElement), true);
    assert.deepEqual(await active.evaluate(ring), ['2px', 'rgb(93, 50, 151)', '1px']);
    await page.reload();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    assert.equal(await state(), 'expanded');
    await page.screenshot({path: output + '/contents-expanded.png'});
    await require('./browser_annotation_tasks.cjs').reviewGuideline(page);
    await page.locator('#annotation-question').locator('input[value=recommendation]').click();

    const block = page.locator('.annotation-paragraph [data-source-block]').first();
    await block.evaluate(node => {
      const nodeText = node.firstChild;
      node.dispatchEvent(new MouseEvent('mousedown', {bubbles:true}));
      window.getSelection().setBaseAndExtent(nodeText, 0, nodeText, 12);
      node.dispatchEvent(new MouseEvent('mouseup', {bubbles:true}));
    });
    const selection = () => page.evaluate(() => window.getSelection().toString());
    const selected = await selection();
    assert.ok(selected);
    const menu = page.locator('.annotation-selection-menu:visible');
    assert.equal(await menu.count(), 1);
    const visibleAnchor = () => page.evaluate(() => {
      const toolbarBottom = document.querySelector('.annotation-document-tools').getBoundingClientRect().bottom;
      const paneBottom = document.querySelector('.annotation-document').getBoundingClientRect().bottom;
      const visible = [...document.querySelectorAll('.annotation-document [data-source-block]')].find(node => {
        const rect = node.getBoundingClientRect();
        return rect.height > 0 && rect.bottom > toolbarBottom && rect.top < paneBottom;
      });
      return [visible.id, visible.getBoundingClientRect().top - toolbarBottom];
    });
    const [anchorId, anchorOffset] = await visibleAnchor();
    let writes = 0;
    const countWrites = request => { if (request.method() === 'POST') writes++; };
    page.on('request', countWrites);
    await toggle.click();
    assert.equal(await selection(), selected);
    assert.equal(await menu.count(), 1);
    const [nextAnchor, nextOffset] = await visibleAnchor();
    assert.equal(nextAnchor, anchorId);
    assert.ok(Math.abs(nextOffset - anchorOffset) <= 8);
    assert.equal(await state(), 'collapsed');
    assert.equal(await page.locator('.annotation-workplace').evaluate(node => node.getAnimations({subtree:true}).length), 0);
    page.off('request', countWrites);
    assert.equal(writes, 0);

    for (const width of [1000, 500]) {
      await page.setViewportSize({width,height:900});
      assert.equal(await state(), 'collapsed');
      near([(await toc.boundingBox()).height, (await links.first().boundingBox()).width], [62,44]);
      assert.ok(await toc.locator('ul').evaluate(list => getComputedStyle(list).overflowX === 'auto'));
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    }
    await page.screenshot({path: output + '/contents-mobile.png'});
    await page.setViewportSize({width:1440,height:900});

    const numberedUrl = base + '/annotations?document=' + manifest.numbered;
    const jsOff = await browser.newContext({javaScriptEnabled:false, storageState:await page.context().storageState()});
    const fallback = await jsOff.newPage();
    await fallback.goto(numberedUrl);
    assert.deepEqual(await fallback.locator('.annotation-confirm-contents-number').allTextContents(), ['–','1','2','–']);
    await page.goto(numberedUrl);
    assert.deepEqual(await numbers.allTextContents(), ['–','1','2','–']);
    assert.equal(await page.locator('#heading-2').inputValue(), '1 Inleiding');
    await confirm.click();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    assert.deepEqual(await links.locator('.annotation-contents-number').allTextContents(), ['–','1','2','–']);
    assert.equal(await toc.getByRole('link', {name:'Samenvatting', exact:true}).count(), 1);
    assert.equal(await toc.locator('.annotation-contents-title').nth(1).textContent(), 'Inleiding');

    await require('./browser_annotation_tasks.cjs').reviewGuideline(page);
    // A real coverage refresh replaces the TOC while its toggle owns focus.
    await page.getByRole('button', {name:'Annoteren afronden en controleren'}).click();
    await require('./browser_finish_route.cjs').checkSourcePanel(page);
    await page.locator('#annotation-document-check-title').waitFor();
    assert.equal(await toggle.isVisible(), false);
    await toc.getByRole('button', {name:'Dekking hele richtlijn controleren'}).click();
    await toc.locator('[data-section-status=open]').first().waitFor();
    await toc.getByRole('button',{name:/Nakijken in Annoteren/}).first().click();
    await toc.getByRole('button', {name:'Markeer als nagekeken', exact:false}).first().click();
    await toc.locator('[data-section-status=checked]').waitFor();
    await page.getByRole('link',{name:'Open selectieoverzicht'}).click();
    await require('./browser_finish_route.cjs').checkSourcePanel(page);
    await page.locator('#annotation-document-check-title').waitFor();
    let releaseCoverage;
    const coverageGate = new Promise(resolve => { releaseCoverage = resolve; });
    await page.route('**/annotations/section-coverage?*', async route => {
      await coverageGate;
      await route.continue();
    });
    await page.getByRole('link', {name:'Terug naar annoteren'}).click();
    await toggle.waitFor();
    assert.equal(await state(), 'collapsed');
    await page.locator('#annotation-editor-inputs:enabled').waitFor({state:'attached'});
    await toggle.focus();
    releaseCoverage();
    await toc.locator('li[data-contents-top][data-chapter-status=checked]').waitFor();
    assert.equal(await toc.locator('li[data-contents-top][data-chapter-status]').count(), 4);
    assert.equal(await toggle.getAttribute('aria-expanded'), 'false');
    assert.equal(await toggle.evaluate(node => node === document.activeElement), true);
    assert.equal(await toc.getByRole('button', {name:'Markeer als nagekeken', exact:false}).count(), 0);
    await page.unroute('**/annotations/section-coverage?*');
    await page.getByRole('link', {name:'Open selectieoverzicht'}).click();
    await require('./browser_finish_route.cjs').checkSourcePanel(page);
    await page.locator('#annotation-document-check-title').waitFor();
    assert.equal(await toggle.isVisible(), false);
    assert.equal(await state(), null);

    await page.evaluate(key => localStorage.removeItem(key), preference);
    const coldContext = await browser.newContext({viewport:{width:500,height:900},
      storageState:await page.context().storageState()});
    const fresh = await coldContext.newPage();
    await fresh.route('**/annotations/assets/**/editor.js', route => route.abort());
    await fresh.goto(workspace);
    assert.equal(await fresh.locator('html').getAttribute('data-annotation-contents'), 'collapsed');
    await coldContext.close();
    await fallback.goto(workspace);
    assert.equal(await fallback.locator('.annotation-contents-toggle').isVisible(), false);
    assert.equal(await fallback.locator('.annotation-contents a:visible').count(), 7);
    assert.deepEqual(await fallback.locator('.annotation-contents-number').allTextContents(), expected);
    await jsOff.close();
    assert.ok(await active.count() <= 1);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
