// Keyboard, responsive layout, navigation and session warning in the actual console header.
const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE);
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {withBrowserEvidence}=require('./browser_evidence.cjs');

async function checkRaadImage(page) {
  const button = page.getByRole('button', {name:'Open Raad: hulp, meldingen en weergavecontrole', exact:true});
  const image = button.locator('img');
  const picker = page.locator('[data-theme-picker]');
  const original = await picker.inputValue();
  for (const theme of ['light', 'dark']) {
    // The theme picker sits inside the collapsed menu on narrow screens.
    await picker.selectOption(theme, {force:true});
    assert.equal(await page.locator('html').getAttribute('data-theme'), theme);
    await image.waitFor({state:'visible'});
    const rendered = await image.evaluate(async node => {
      await node.decode();
      return [new URL(node.currentSrc).pathname, node.naturalWidth, node.naturalHeight, getComputedStyle(node).objectFit];
    });
    assert.deepEqual(rendered, ['/brand/nox.png', 1024, 1536, 'contain'], 'Raad image in ' + theme);
  }
  await picker.selectOption(original, {force:true});
}

async function checkConsoleHeader(page, base, directory, isReviewer) {
  const routes = isReviewer ? [['/publish', 403, 'Actie niet uitgevoerd']] : [
    ['/', 200, 'Mijn werk'], ['/ingest', 200, 'Document inleveren'],
    ['/source-selection', 200, 'Vorming'], ['/review', 200, 'Review'],
    ['/publish', 200, 'Publiceren'], ['/tree', 200, 'Documenten'],
    ['/settings', 200, 'Instellingen'], ['/over-console', 200, 'Metis uitgelegd'],
  ];
  for (const [width, height] of isReviewer ? [[320, 844]] : [[390, 844], [1360, 900], [1440, 900], [1680, 900]]) {
    await page.setViewportSize({width, height});
    for (const [path, status, heading] of width <= 390 ? routes : [routes[0], routes[1]]) {
      const response = await page.goto(base + path);
      assert.equal(response.status(), status, path);
      await page.getByRole('heading', {name:heading, exact:true}).first().waitFor();
      const header = page.locator('header.topbar');
      const menu = header.getByRole('button', {name:'Menu', exact:true});
      const nav = header.getByRole('navigation');
      const home = nav.getByRole('link', {name:'Mijn werk', exact:true});
      const current = nav.locator('a[aria-current="page"]');
      const checkPrimaryLinks = async () => {
        assert.deepEqual((await nav.getByRole('link').allTextContents()).slice(0, 2), ['Mijn werk', 'Inleveren']);
        assert.equal(await home.getAttribute('href'), '/');
        assert.equal(await header.locator('.metis-brand').getAttribute('aria-current'), null);
        if (path === '/' || path === '/ingest') {
          assert.equal(await current.count(), 1);
          assert.equal(await current.textContent(), path === '/' ? 'Mijn werk' : 'Inleveren');
        }
        if (path === '/') {
          const style = await home.evaluate(link => {
            const {backgroundColor, boxShadow, color} = getComputedStyle(link);
            return {backgroundColor, boxShadow, color};
          });
          assert.equal(style.backgroundColor, 'rgb(234, 248, 248)');
          assert.match(style.boxShadow, /rgb\(69, 170, 199\).*inset/);
          assert.equal(style.color, 'rgb(93, 50, 151)');
        }
      };
      if (path === '/ingest' || isReviewer)
        await page.screenshot({path:directory + '/console-header-' + width + '-start.png'});
      await page.keyboard.press('Tab');
      const skip = page.getByRole('link', {name:'Naar hoofdinhoud', exact:true});
      assert.equal(await skip.count(), 1, path + ' exposes one skip link');
      assert.ok(await skip.evaluate(link => link === document.activeElement), path + ' first Tab');
      if (path === '/ingest' && width === 390)
        await page.screenshot({path:directory + '/console-header-390-skip-link.png'});
      await page.keyboard.press('Enter');
      const main = page.getByRole('main');
      assert.equal(await main.count(), 1, path);
      assert.ok(await main.evaluate(node => node === document.activeElement), path + ' skip target');
      assert.equal(await header.evaluate(node => node.closest('main') !== null), false, path);
      if (path === '/over-console') assert.equal(await main.getAttribute('id'), 'uitleg-inhoud');
      if (isReviewer) assert.equal(await main.locator('[data-error-code]').count(), 1);

      if (width <= 390) {
        assert.equal(await menu.getAttribute('aria-expanded'), 'false', path);
        assert.equal(await header.getByRole('button', {name:'Uitloggen'}).count(), 0, path);
        assert.equal(await menu.innerText(), 'Menu', path);
        assert.equal(await home.count(), 0, path + ' closed menu');
        if (path === '/' || path === '/ingest' || isReviewer) {
          if (!isReviewer) {
            const height = (await header.boundingBox()).height;
            assert.ok(height <= 160, '390 px compact header');
            fs.writeFileSync(directory + '/console-header-geometry.json',
              JSON.stringify({viewport:width, closedHeaderHeight:height, maxHeight:160}));
          }
          await menu.focus();
          await page.keyboard.press(isReviewer ? 'Space' : 'Enter');
          assert.equal(await menu.getAttribute('aria-expanded'), 'true');
          await checkPrimaryLinks();
          await page.keyboard.press('Tab');
          assert.ok(await header.locator('nav.rooms a').first()
            .evaluate(link => link === document.activeElement), 'keyboard reaches first menu link');
          await header.getByRole('button', {name:'Uitloggen'}).waitFor();
          assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'no horizontal overflow');
          const screenshot = path === '/' ? 'mijn-werk-' + width + '-menu-open' : 'console-header-' + width + '-open';
          await page.screenshot({path:directory + '/' + screenshot + '.png'});
          await page.keyboard.press('Escape');
          assert.equal(await menu.getAttribute('aria-expanded'), 'false');
          assert.ok(await menu.evaluate(button => button === document.activeElement), 'Escape restores focus');
          if (path === '/ingest' && !isReviewer) {
            await menu.click();
            const theme = header.getByRole('combobox', {name:'Weergave'});
            const previous = await theme.inputValue();
            await theme.selectOption(previous === 'dark' ? 'light' : 'dark');
            assert.notEqual(await theme.inputValue(), previous);
            await theme.selectOption(previous);
            await header.getByRole('link', {name:'Vorming', exact:true}).click();
            assert.equal(new URL(page.url()).pathname, '/source-selection');
          }
        }
      } else {
        assert.equal(await menu.count(), 0);
        await checkPrimaryLinks();
        const name = header.locator('.who-name');
        assert.equal(await name.textContent(), 'Robin Jansen');
        const nameGeometry = await name.evaluate(name => {
          const text = document.createRange();
          text.selectNodeContents(name);
          return {
            endGap: name.closest('.topbar').getBoundingClientRect().right - text.getBoundingClientRect().right,
            lines: text.getClientRects().length,
          };
        });
        assert.equal(nameGeometry.lines, 1, 'the display name fits on one line at ' + width + ' px');
        assert.ok(nameGeometry.endGap >= 32, 'name has room to the right of its last letter: ' + nameGeometry.endGap);
        const centers = await header.locator('.brand, .rooms, .theme-picker, .who')
          .evaluateAll(nodes => nodes.map(node => {
            const rect = node.getBoundingClientRect();
            return rect.top + rect.height / 2;
          }));
        assert.equal(centers.length, 4);
        // The header may wrap at narrower desktop widths so the name stays readable with any system font.
        if (width >= 1680)
          assert.ok(Math.max(...centers) - Math.min(...centers) < 1, 'wide desktop header stays on one row');
      }
    }
  }
}

async function checkSessionWarning(page, base, directory) {
  const warning = page.getByRole('region', {name:/Je sessie/});
  const clock = warning.getByRole('timer', {name:'Resterende sessietijd'});
  const message = warning.getByRole('alert');
  const owl = page.locator('[data-care-toggle]');
  let status = {remaining_seconds: 121, warning_reason: 'idle'};
  await page.route('**/session/status', route => route.fulfill({json:status}));
  await page.emulateMedia({colorScheme:'light', reducedMotion:'reduce'});
  const start = new Date('2026-12-04T08:00:00Z');
  await page.clock.install({time:start});
  await page.clock.pauseAt(new Date(start.getTime() + 1000));

  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({width,height:844});
    const polled = page.waitForResponse(base + '/session/status');
    await page.goto(base + '/');
    await (await polled).finished();
    assert.equal(await warning.count(), 0, '121 seconds leaves the warning hidden');
    const owlBefore = await owl.boundingBox();
    await page.clock.runFor(1000);
    await warning.waitFor();
    assert.equal(await clock.textContent(), '2:00');
    await page.clock.runFor(12000);
    assert.equal(await clock.textContent(), '1:48');
    assert.equal(await message.locator('p').textContent(), 'Je wordt wegens inactiviteit automatisch uitgelogd.');
    const action = warning.getByRole('button', {name:'Blijf ingelogd'});
    const strip = await warning.boundingBox();
    const header = await page.locator('.topbar').boundingBox();
    const time = await clock.boundingBox();
    assert.equal(strip.x, header.x);
    assert.equal(strip.width, header.width);
    assert.equal(strip.y, header.y + header.height);
    assert.ok(time.x < (await message.boundingBox()).x);
    const button = await action.boundingBox();
    assert.ok(button.x > time.x + time.width);
    if (width > 560)
      assert.ok(Math.abs((button.y + button.height / 2) - (time.y + time.height / 2)) < 1);
    assert.deepEqual(await owl.boundingBox(), owlBefore, 'Raad stays in the same corner');
    const colors = await clock.evaluate(node => {
      const style = getComputedStyle(node);
      return [style.color, style.borderTopColor, style.backgroundColor];
    });
    assert.deepEqual(colors, ['rgb(226, 49, 0)', 'rgb(226, 49, 0)', 'rgb(255, 255, 255)']);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.screenshot({path:directory + '/sessiewaarschuwing-' + width + '.png', animations:'disabled'});

    await page.locator('main').evaluate(main => { main.style.minHeight = '200vh'; window.scrollTo(0, 500); });
    assert.ok(await page.evaluate(() => scrollY > 0));
    assert.ok((await warning.boundingBox()).y < 200, 'the warning stays below the navigation while scrolling');
  }

  status = {remaining_seconds: 1, warning_reason: 'absolute'};
  await page.reload();
  await warning.waitFor();
  await warning.getByRole('button', {name:'Opnieuw aanmelden'}).waitFor();
  assert.equal(await message.locator('p').textContent(), 'Je maximale sessieduur is bijna bereikt. Meld opnieuw aan.');
  await page.clock.runFor(1000);
  assert.equal(await clock.textContent(), '0:00');
  assert.equal(await message.locator('strong').textContent(), 'Je sessie is verlopen');
  assert.equal(await message.locator('p').textContent(), 'Je sessie is verlopen. Meld opnieuw aan om verder te gaan.');
  await warning.getByRole('button', {name:'Opnieuw aanmelden'}).waitFor();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
}

async function checkMyWorkAttention(page, base, directory) {
  const setStage = async stage => {
    const response = await page.request.post(base + '/browser-my-work-stage', {data:{stage}});
    assert.ok(response.ok());
  };
  await setStage('initial');
  await page.emulateMedia({colorScheme:'light'});
  await page.clock.install();
  const title = page.getByRole('heading', {name:'Mijn werk', exact:true});
  const metrics = page.getByRole('navigation', {name:'Overzichten'});
  const attention = page.getByRole('region', {name:'Vraagt jouw aandacht'});
  const band = attention.getByRole('heading', {name:'Vraagt jouw aandacht'});
  const rows = attention.getByRole('listitem');
  const collapsedTitles = ['Werkinstructie valpreventie', 'Richtlijn samenwerking', 'Protocol veilig werken'];
  const visibleTitles = () => rows.locator('strong').allTextContents();
  const disclosure = attention.getByRole('button', {name:/Zie meer|Toon minder/});

  try {
    for (const width of [1440, 390, 320]) {
      await page.setViewportSize({width,height:900});
      await page.goto(base + '/');
      await disclosure.waitFor();
      assert.deepEqual(await metrics.getByRole('link').locator('span:first-child').allTextContents(), [
        'Documenten', 'Kennisobjecten in review', 'Gepubliceerde kennisobjecten',
      ]);
      const [headingBox, metricBox, attentionBox] = await Promise.all(
        [title.boundingBox(), metrics.boundingBox(), attention.boundingBox()]);
      assert.ok(headingBox.y + headingBox.height < metricBox.y);
      assert.ok(metricBox.y + metricBox.height < attentionBox.y);
      assert.equal(headingBox.x, metricBox.x);
      assert.ok(Math.abs(attentionBox.x - metricBox.x) <= 1);
      assert.ok(Math.abs(attentionBox.x + attentionBox.width - metricBox.x - metricBox.width) <= 1);
      assert.equal(await title.evaluate(node => getComputedStyle(node).backgroundColor), 'rgba(0, 0, 0, 0)');
      assert.equal(await band.evaluate(node => getComputedStyle(node).backgroundColor), 'rgb(234, 248, 248)');
      assert.deepEqual(await attention.getByRole('heading', {level:3}).allTextContents(), [
        'Vorming (3)', 'Review (2)', 'Publicatie (2)',
      ]);
      assert.deepEqual(await visibleTitles(), collapsedTitles);
      assert.equal(await disclosure.textContent(), 'Zie meer (nog 4)');
      assert.equal(await disclosure.getAttribute('aria-expanded'), 'false');
      const positions = await rows.getByRole('link').evaluateAll(links => links.map(link => {
        const row = link.closest('li').getBoundingClientRect();
        const action = link.getBoundingClientRect();
        return {endGap:row.right - action.right, color:getComputedStyle(link).backgroundColor};
      }));
      assert.ok(positions.every(({endGap,color}) => endGap < 1 && color === 'rgb(93, 50, 151)'));
      assert.equal(await attention.evaluate(node => getComputedStyle(node).animationName), 'none');
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      if (width !== 320) await page.screenshot({path:directory + '/mijn-werk-aandacht-' + width + '.png'});

      await disclosure.focus();
      await page.keyboard.press('Enter');
      assert.equal(await disclosure.textContent(), 'Toon minder');
      assert.equal(await disclosure.getAttribute('aria-expanded'), 'true');
      assert.deepEqual(await visibleTitles(), [
        ...collapsedTitles.slice(0, 1), 'Handleiding overdracht', 'Stappenplan dagelijkse zorg',
        'Richtlijn samenwerking', 'Zorgplan evalueren', 'Protocol veilig werken', 'Werkwijze verslaglegging',
      ]);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      if (width !== 320)
        await page.screenshot({path:directory + '/mijn-werk-aandacht-' + width + '-open.png', fullPage:true});
    }

    await page.bringToFront();
    const focusedAction = attention.getByRole('link', {name:'Naar beoordeling — Zorgplan evalueren'});
    await focusedAction.focus();
    await setStage('refreshed');
    await page.clock.fastForward(15000);
    await attention.getByText('Nieuwe bron na verversing', {exact:true}).waitFor();
    assert.equal(await rows.count(), 8);
    assert.equal(await disclosure.textContent(), 'Toon minder');
    assert.equal(await disclosure.getAttribute('aria-expanded'), 'true');
    assert.ok(await focusedAction.evaluate(node => node === document.activeElement));
    await disclosure.click();
    assert.deepEqual(await visibleTitles(), collapsedTitles);
    assert.equal(await disclosure.textContent(), 'Zie meer (nog 5)');

    await setStage('single');
    await page.reload();
    assert.deepEqual(await visibleTitles(), collapsedTitles);
    assert.equal(await disclosure.count(), 0);

    await checkMyWorkRecovery(page, base, directory, setStage);
  } finally {
    await setStage(null);
  }
}

async function checkMyWorkRecovery(page, base, directory, setStage) {
  const attention = page.getByRole('region', {name:'Vraagt jouw aandacht'});
  const empty = attention.getByText('Er zijn geen taken die jouw aandacht vragen.', {exact:true});
  const counters = page.getByRole('navigation', {name:'Overzichten'}).getByRole('status');
  const tasks = attention.getByRole('listitem').locator('strong');
  const freshness = page.locator('[data-my-work-freshness]');
  const statusUrl = base + '/mijn-werk/status';

  await page.setViewportSize({width:1440,height:900});
  await setStage('empty');
  await page.reload();
  await empty.waitFor();
  assert.equal(await attention.getByRole('heading', {level:3}).count(), 0);
  assert.equal(await attention.getByRole('button').count(), 0);
  await page.screenshot({path:directory + '/mijn-werk-leeg.png'});

  await page.setViewportSize({width:390,height:900});
  await setStage('partial');
  await page.reload();
  const retryWorkplace = attention.getByRole('button', {name:'Opnieuw proberen'});
  assert.deepEqual(await attention.getByRole('heading', {level:3}).allTextContents(), ['Vorming (3)', 'Review']);
  assert.equal(await attention.getByText('Niet geladen', {exact:true}).count(), 1);
  assert.equal(await retryWorkplace.count(), 1);
  assert.ok(await retryWorkplace.evaluate(button => {
    const row = button.closest('.my-work-action').getBoundingClientRect();
    return Math.abs(row.right - button.getBoundingClientRect().right) < 1;
  }));
  assert.equal(await empty.isVisible(), false);
  assert.equal(await freshness.isVisible(), false);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.screenshot({path:directory + '/mijn-werk-deels-geladen.png', fullPage:true});

  await setStage('initial');
  await retryWorkplace.click();
  await attention.getByRole('heading', {name:'Review (2)', exact:true}).waitFor();
  assert.equal(await retryWorkplace.count(), 0);
  await page.setViewportSize({width:1440,height:900});
  await attention.getByRole('button', {name:'Zie meer (nog 4)'}).click();
  const previous = {counters:await counters.allTextContents(), tasks:await tasks.allTextContents()};

  let release;
  const pending = new Promise(resolve => { release = resolve; });
  await page.route(statusUrl, async route => {
    await pending;
    await route.fulfill({status:503, json:{documents:null, review:0, review_visible:true, published:0, actions_html:''}});
  }, {times:1});
  const requested = page.waitForRequest(statusUrl);
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted:true})));
  try {
    await requested;
    assert.deepEqual(await counters.allTextContents(), previous.counters);
    assert.deepEqual(await tasks.allTextContents(), previous.tasks);
    assert.equal(await empty.isVisible(), false);
    assert.equal(await freshness.isVisible(), false);
  } finally {
    release();
  }
  await freshness.waitFor();
  assert.match(await freshness.getByRole('status').textContent(), /Niet bijgewerkt sinds/);
  assert.ok(Number.isFinite(Date.parse(await freshness.locator('time').getAttribute('datetime'))));
  assert.deepEqual(await counters.allTextContents(), previous.counters);
  assert.deepEqual(await tasks.allTextContents(), previous.tasks);
  assert.equal(await attention.getByRole('button', {name:'Toon minder'}).count(), 1);
  await page.screenshot({path:directory + '/mijn-werk-laatste-stand.png', fullPage:true});

  await setStage('empty');
  await freshness.getByRole('button', {name:'Opnieuw proberen'}).click();
  await empty.waitFor();
  assert.equal(await freshness.isVisible(), false);
  assert.equal(await tasks.count(), 0);
}

(async()=>{
  const base=process.env.METIS_BROWSER_BASE;
  const directory=process.env.METIS_BROWSER_OUTPUT;
  await withBrowserEvidence(chromium, {base, output:directory, label:'console-header',
    launchOptions:{headless:true,executablePath:process.env.METIS_BROWSER_EXECUTABLE}}, async ({newContext})=>{
    const manifest=await (await fetch(base+'/browser-manifest')).json();
    for(const username of [manifest.author, manifest.reviewer]){
      const context=await newContext();
      const page=await context.newPage();
      await page.goto(base+'/login');
      await page.locator('[name=username]').fill(username);
      await page.locator('[name=password]').fill(manifest.password);
      await Promise.all([page.waitForURL(base+'/'),page.locator('button[type=submit]').click()]);
      await checkConsoleHeader(page, base, directory, username===manifest.reviewer);
      if (username===manifest.author) {
        const sessionContext = await newContext({storageState:await context.storageState()});
        try {
          await checkSessionWarning(await sessionContext.newPage(), base, directory);
        } finally {
          await sessionContext.close();
        }
        const attentionContext = await newContext({storageState:await context.storageState()});
        try {
          await checkMyWorkAttention(await attentionContext.newPage(), base, directory);
        } finally {
          await attentionContext.close();
        }
        for (const width of [390, 1440]) {
          await page.setViewportSize({width,height:900});
          await page.goto(base+'/');
          await checkRaadImage(page);
          const card = page.getByRole('link', {name:/Documenten/}).filter({has:page.locator('[data-my-work-count]')});
          await card.waitFor();
          assert.match(await card.innerText(), /[0-9]/);
          assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
          await page.screenshot({path:directory+'/mijn-werk-'+width+'.png'});
          await card.click();
          await page.getByRole('heading', {name:'Documenten',exact:true}).waitFor();
          await page.locator('header .metis-brand').click();
          await page.getByRole('heading', {name:'Mijn werk',exact:true}).waitFor();
        }
      }
      if (username===manifest.author) {
        const fallback = await newContext({javaScriptEnabled:false, viewport:{width:390,height:844},
          storageState:await context.storageState()});
        try {
          const noScript = await fallback.newPage();
          await noScript.goto(base + '/ingest');
          await noScript.getByRole('link', {name:'Vorming', exact:true}).waitFor();
          await noScript.keyboard.press('Tab');
          await noScript.keyboard.press('Enter');
          assert.ok(await noScript.getByRole('main').evaluate(node => node === document.activeElement));
        } finally {
          await fallback.close();
        }
      }
      await page.clock.install();
      await page.goto(base+'/');
      if (username===manifest.author) {
        const count = page.locator('[data-my-work-metric="documents"] [data-my-work-count]');
        const before = Number(await count.textContent());
        const writerContext = await newContext();
        try {
          const writer = await writerContext.newPage();
          await writer.goto(base+'/login');
          await writer.locator('[name=username]').fill(manifest.author);
          await writer.locator('[name=password]').fill(manifest.password);
          await Promise.all([writer.waitForURL(base+'/'), writer.locator('button[type=submit]').click()]);
          await writer.goto(base+'/ingest');
          await writer.locator('[name=file]').setInputFiles({name:'dashboard-test.html',mimeType:'text/html',
            buffer:Buffer.from('<html><body><p>Beoordeel voorlichting.</p></body></html>')});
          await writer.locator('[name=title]').fill('Dashboardtest');
          await writer.locator('[name=version]').fill('1');
          await writer.locator('[name=date]').fill('2026-10-09');
          await writer.locator('[name=family]').fill('fixture');
          await writer.locator('[name=review_option][value=one_other]').check();
          const reviewers = writer.locator('[name=review_reviewers]');
          const reviewerOption = reviewers.locator('option').filter({hasText:'('+manifest.reviewer+')'});
          await reviewers.selectOption(await reviewerOption.getAttribute('value'));
          await Promise.all([writer.waitForURL('**/annotations?**'), writer.locator('#ingest-submit').click()]);
        } finally {
          await writerContext.close();
        }
        await page.bringToFront();
        await page.clock.fastForward(15000);
        await page.waitForFunction(value => document.querySelector('[data-my-work-metric="documents"] [data-my-work-count]').textContent === value,
          String(before+1));
      }
      await context.clearCookies();
      await page.clock.fastForward(15000);
      await page.locator('[data-my-work-signed-out]').waitFor();
      assert.ok((await page.locator('[data-my-work-count]').allTextContents()).every(value => value === ''));
      assert.equal(await page.locator('[data-my-work-actions]').textContent(), '');
      await context.close();
    }
  });
})().catch(error => { console.error(error); process.exitCode=1; });
