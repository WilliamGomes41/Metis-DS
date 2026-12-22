const assert = require('node:assert/strict');
const {METIS_BROWSER_BASE:base, METIS_BROWSER_OUTPUT:output} = process.env;
const read = async path => (await fetch(base + path)).json();
const group = page => page.locator('[data-care-companion]');
const button = (page, name) => group(page).getByRole('button', {name, exact:true});
const mode = page => group(page).getAttribute('data-position');
const settle = page => page.waitForTimeout(650);

async function gesture(page, owl, panel) {
  await page.clock.install();
  await page.goto(base + '/ingest');
  await page.locator('[name=title]').focus();
  await panel.evaluate(node => {
    window.openings = 0;
    new MutationObserver(changes => window.openings += changes.length).observe(node, {attributeFilter:['hidden']});
  });
  const original = await owl.elementHandle();
  // Keep the gap exact even when the runner is scheduling other browsers.
  const box = await owl.boundingBox();
  const click = () => page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await page.clock.pauseAt(new Date(await page.evaluate(() => Date.now()) + 2000));
  await click();
  await page.clock.runFor(420);
  await click();
  await page.clock.runFor(650);
  await page.clock.resume();
  assert.equal(await mode(page), 'follow');
  assert.equal(await page.evaluate(() => window.openings), 0);
  assert.ok(await page.locator('[name=title]:focus').count());
  await page.screenshot({path:output + '/follow.png'});
  await owl.dblclick();
  assert.equal(await mode(page), 'home');
  assert.ok(await original.evaluate(node => node === document.querySelector('[data-care-toggle]')));
  await owl.click();
  await panel.waitFor();
  await button(page, 'Volg mij').focus();
  await page.keyboard.press('Enter');
  assert.equal(await mode(page), 'follow');
  await button(page, 'Zet vast').tap();
  assert.equal(await mode(page), 'fixed');
  await button(page, 'Terug naar onder').tap();
  assert.equal(await mode(page), 'home');
  await owl.tap();
  await button(page, 'Volg mij').tap();
  assert.equal(await mode(page), 'follow');
  await owl.focus();
  await page.keyboard.press('ArrowUp');
  assert.equal(await mode(page), 'fixed');
  await page.reload();
  assert.equal(await owl.count(), 1);
  assert.ok(await panel.isHidden());
}

async function placement(page, owl) {
  await page.goto(base + '/ingest');
  await owl.dblclick();
  const select = node => node.evaluate(n => getSelection().selectAllChildren(n));
  const heading = page.locator('main h1').first();
  const initial = await owl.boundingBox();
  await select(heading);
  await settle(page);
  const moved = await owl.boundingBox();
  const source = await heading.boundingBox();
  assert.ok(moved.x > source.x && moved.y < initial.y && Math.abs(moved.y - source.y) < 120);
  await page.evaluate(() => {
    const dialog = document.createElement('dialog');
    document.body.append(dialog);
    dialog.showModal();
  });
  await select(page.locator('main label').last());
  await settle(page);
  assert.deepEqual(await owl.boundingBox(), moved);
  await page.locator('dialog[open]').evaluate(d => d.close());
  await page.evaluate(() => {
    const menu = document.createElement('div');
    menu.setAttribute('role','menu');
    menu.textContent = 'Keuzes';
    document.body.prepend(menu);
  });
  await select(page.locator('main label').first());
  await settle(page);
  assert.deepEqual(await owl.boundingBox(), moved);
  await page.locator('[role=menu]').first().evaluate(n => n.remove());
  await page.mouse.move(30, 210);
  await page.mouse.down();
  await select(heading);
  await settle(page);
  assert.deepEqual(await owl.boundingBox(), moved);
  await page.mouse.up();
  await page.locator('[name=title]').fill('Handmatig');
  await page.mouse.wheel(0, 100);
  assert.deepEqual(await owl.boundingBox(), moved);
  await settle(page);
  const box = await owl.boundingBox();
  await page.mouse.move(box.x + 25, box.y + 25);
  await page.mouse.down();
  await page.mouse.move(box.x - 20, box.y + 130, {steps:5});
  await page.mouse.up();
  const fixed = await owl.boundingBox();
  assert.equal(await mode(page), 'fixed');
  assert.notDeepEqual(fixed, box);
  await select(heading);
  await settle(page);
  assert.deepEqual(await owl.boundingBox(), fixed);
  assert.ok(await page.locator('.care-panel').isHidden());
}

async function balloon(page, owl) {
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.goto(base + '/ingest');
  const cdp = await page.context().newCDPSession(page);
  for (const width of [390,320]) {
    await page.setViewportSize({width,height:900});
    await page.evaluate(() => {
      document.querySelector('[data-session-warning]').hidden = false;
      document.querySelector('main h1').setAttribute('tabindex','-1');
      document.querySelector('main h1').focus();
    });
    await owl.dblclick({delay:100});
    await settle(page);
    const bubble = page.locator('.care-balloon');
    assert.ok(await bubble.isVisible());
    assert.ok(await page.locator('main h1:focus').count());
    assert.equal(await owl.evaluate(n => n.getAnimations().length), 0);
    const verify = () => group(page).evaluate(n => {
      const r = n.getBoundingClientRect(), v = visualViewport;
      const covered = [...document.querySelectorAll('[data-session-warning], main button, main input, main select, main h1, [data-source-block]')]
        .filter(el => el.getClientRects().length).some(el => {
          const b = el.getBoundingClientRect();
          return r.left < b.right && r.right > b.left && r.top < b.bottom && r.bottom > b.top;
        });
      return !covered && r.left >= v.offsetLeft && r.right <= v.offsetLeft + v.width + 1 &&
        r.top >= v.offsetTop && r.bottom <= v.offsetTop + v.height + 1;
    });
    assert.ok(await verify());
    await page.screenshot({path:output + '/follow-' + width + '.png'});
    if (width === 390) {
      await page.goto(base + '/annotations?document=' + (await read('/browser-cards')).richtlijn);
      const source = page.locator('[data-source-block]').last();
      await source.waitFor();
      await source.evaluate(n => {
        n.scrollIntoView({block:'center'});
        getSelection().selectAllChildren(n);
      });
      await owl.dblclick();
      await settle(page);
      assert.ok(await verify());
      await cdp.send('Emulation.setPageScaleFactor', {pageScaleFactor:1.25});
      await settle(page);
      assert.equal(await page.evaluate(() => visualViewport.scale), 1.25);
      await page.screenshot({path:output + '/zoom.png'});
      assert.ok(await verify());
      assert.ok(await page.evaluate(() => getSelection().toString().includes('Nox,')));
      // A wider system font used by Linux runners can wrap the second action
      // onto a third row and put the balloon over the active question.
      await page.addStyleTag({content:':root { --font-body: "DejaVu Sans", sans-serif; }'});
      await source.evaluate(n => n.scrollIntoView({block:'center'}));
      await settle(page);
      await page.screenshot({path:output + '/zoom-wide.png'});
      assert.ok(await verify(), 'wide font at 125% zoom');
      await cdp.send('Emulation.setPageScaleFactor', {pageScaleFactor:1});
      await settle(page);
    }
    await button(page, 'Sluit tekstballon').click();
    assert.ok(await bubble.isHidden());
    await owl.dblclick();
    await page.goto(base + '/ingest');
  }

  // A passage taller than the viewport leaves neither margin nor a gap.
  await page.goto(base + '/annotations?document=' + (await read('/browser-cards')).richtlijn);
  await page.addStyleTag({content:':root { --font-body: "DejaVu Sans", sans-serif; }'});
  const passage = page.locator('[data-source-block]').last();
  await passage.evaluate(n => {
    n.style.display = 'block';
    n.textContent = (n.textContent + ' ').repeat(140);
    n.scrollIntoView({block:'center'});
    getSelection().selectAllChildren(n);
  });
  const originalY = await page.evaluate(() => scrollY);
  assert.ok(originalY > 0);
  await owl.dblclick();
  await settle(page);
  await page.screenshot({path:output + '/dense.png'});
  const free = () => group(page).evaluate(n => {
    const box = n.getBoundingClientRect();
    const area = n.closest('.shell').getBoundingClientRect();
    return area.bottom <= box.top && box.bottom <= innerHeight &&
      document.elementsFromPoint(box.left + 20, box.top + 20).every(el => !el.closest('[data-source-block]'));
  });
  assert.ok(await free(), 'long source must have its own visible scroll area');
  const shell = page.locator('.shell');
  assert.equal(await shell.evaluate(n => n.scrollTop), originalY);
  await shell.evaluate(n => n.scrollBy(0, 100));
  await settle(page);
  assert.ok(await free());
  await owl.dblclick();
  assert.equal(await page.evaluate(() => scrollY), originalY + 100);
  assert.ok(await page.evaluate(() => getSelection().toString().includes('Nox,')));
}

async function exercise(page, owl, reset) {
  const cases = await read('/browser-cards');
  for (const [profile, id] of Object.entries(cases)) {
    await page.goto(base + '/annotations?document=' + id);
    const tree = profile === 'beslisboom';
    const source = page.locator(tree ? '#tree-units legend' : '[data-source-block]').filter({hasText:'Nox,'}).first();
    await source.waitFor();
    if (tree) await page.locator('#tree-units input:enabled').first().click();
    else await page.locator('#annotation-question:enabled').waitFor();
    await page.waitForLoadState('networkidle');
    const snapshot = () => page.evaluate(() => ({
      text:document.querySelector('main').innerText,
      fields:[...document.querySelectorAll('main input, main select, main textarea')].map(n => [n.value,n.checked])
    }));
    const before = await snapshot();
    const state = await read('/browser-domain-state');
    const calls = [];
    const record = request => calls.push(new URL(request.url()).pathname);
    page.on('request', record);
    page.on('websocket', socket => calls.push(socket.url()));
    await owl.dblclick();
    assert.equal(await mode(page), 'follow');
    const selected = await source.evaluate(node => {
      getSelection().selectAllChildren(node);
      return getSelection().toString();
    });
    await settle(page);
    assert.match(selected, /Nox,/);
    assert.equal(await page.evaluate(() => getSelection().toString()), selected);
    assert.deepEqual(await snapshot(), before);
    if (reset) {
      // Only test receivers: no audio track or real command is created.
      await group(page).evaluate(n => {
        window.receivers = {listening:true, pending:1, resets:0};
        n.addEventListener('nox:reset', () => { window.receivers.listening = false; window.receivers.resets++; });
        n.addEventListener('nox:reset', () => { window.receivers.pending = 0; });
      });
      await owl.dblclick();
      assert.equal(await mode(page), 'home');
      assert.deepEqual(await page.evaluate(() => window.receivers), {listening:false,pending:0,resets:1});
      assert.equal(await page.evaluate(() => getSelection().toString()), selected);
    }
    await settle(page);
    page.off('request', record);
    assert.deepEqual(calls, []);
    assert.deepEqual(await snapshot(), before);
    assert.equal(await page.evaluate(() => window.micStarts), 0);
    assert.deepEqual(await read('/browser-domain-state'), state);
  }
}
module.exports = {gesture, placement, balloon, detach:(page,owl) => exercise(page,owl,true),
  silent:(page,owl) => exercise(page,owl,false)};
