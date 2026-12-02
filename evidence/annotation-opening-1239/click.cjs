const {
  chromium
} = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const {
  performance
} = require('node:perf_hooks');
const {
  createHash
} = require('node:crypto');
const base = 'http://127.0.0.1:' + process.env.PORT;
const count = Number(process.env.CLICK_N || 40);
const modes = (process.env.CLICK_MODES || 'idle,busy').split(',');
const call = async (path, method = 'GET') => {
  const result = await fetch(base + path, {
    method,
    signal: AbortSignal.timeout(60000)
  });
  if (!result.ok) throw Error('fixture ' + path.split('?')[0] + ' ' + result.status);
  return result.json();
};
const log = entry => console.log(JSON.stringify(entry));
const modeTag = process.env.CLICK_TAG;

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.METIS_BROWSER_EXECUTABLE || undefined,
    headless: true
  });
  try {
    const full = await call('/fixture/state');
    log({
      kind: 'config',
      tag: modeTag,
      n: full.n,
      target: full.target,
      anchor: full.anchor,
      begin: full.begin,
      end: full.end,
      quote_hash: full.quote_hash,
      sections: full.sections,
      totalBlocks: full.blocks,
      objects: full.objects,
      sourceDigest: full.digest,
      extractionHash: full.extraction_hash,
      initial: full.counters
    });
    async function user(name) {
      const ctx = await browser.newContext({
        viewport: {
          width: 1440,
          height: 1000
        }
      });
      const p = await ctx.newPage();
      await p.goto(base + '/login');
      await p.locator('[name=username]').fill(name);
      await p.locator('[name=password]').fill(process.env.FIXTURE_PASSWORD);
      await Promise.all([p.waitForURL(u => u.pathname != '/login'), p.locator('button[type=submit]').click()]);
      return {
        ctx,
        p
      };
    }
    assert.equal(full.visible, full.n + 1);
    assert.equal(full.formed, full.n);
    const a = await user('worker'),
      b = await user('witness');
    async function trial(cache, busy, index, write = false) {
      const p = await b.ctx.newPage(),
        workerPage = busy ? await a.ctx.newPage() : null,
        timed = new Set();
      if (write) p.on('response', async r => {
        if (r.request().method() === 'POST' && new URL(r.url()).pathname === '/annotations/api') {
          const h = await r.request().allHeaders();
          if (h['x-metis-annotation-timing']) timed.add(r.request().postDataJSON().command_id);
          const j = await r.json().catch(() => ({}));
          log({
            kind: 'writer_response',
            status: r.status(),
            code: j.error || j.code || j.message || null
          });
        }
      });
      if (!write) await p.setExtraHTTPHeaders({
        'x-click-measure': '1'
      });
      try {
        await p.goto(base + '/source-selection?selected_document=' + full.target);
        const link = p.locator('[data-source-document="' + full.target + '"]').getByRole('link', {
          name: 'Annoteren',
          exact: true
        });
        await link.waitFor();
        if (cache === 'cold') {
          const cdp = await b.ctx.newCDPSession(p);
          await cdp.send('Network.clearBrowserCache');
          await cdp.detach();
        }
        let other = null,
          job = null;
        if (busy) {
          other = (await call('/fixture/busy', 'POST')).busy;
          await workerPage.goto(base + '/annotations?document=' + other);
          const starter = workerPage.getByRole('button', {
            name: 'Bron openen voor annotatie',
            exact: true
          });
          await starter.waitFor();
          job = starter.click();
          await call('/fixture/interval?wait=begun&sid=' + other);
        }
        const response = p.waitForResponse(r => r.request().isNavigationRequest() && new URL(r.url()).pathname === '/annotations');
        const startWall = Date.now(),
          start = performance.now();
        await link.click();
        await p.locator('#annotation-editor-inputs:enabled').waitFor();
        const hit = p.locator('[data-source-block="' + full.anchor + '"]');
        await hit.waitFor({
          timeout: 15000
        });
        await hit.focus();
        await p.keyboard.press('Home');
        // A single real chord selects a word. Use codepoint movement on the source
        // itself where Control/Shift+Arrow is intentionally reserved to the browser.
        for (let k = 0; k < full.end; k++) await p.keyboard.press('Shift+ArrowRight');
        const role = p.locator('#annotation-selection-menu button[data-add=core]');
        await role.waitFor({
          timeout: 3000
        });
        assert.ok(await role.isEnabled());
        const observation = await p.evaluate(() => {
          const selection = getSelection(),
            range = selection.getRangeAt(0);
          const parent = (node) => (node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement).closest('[data-source-block]');
          const block = parent(range.startContainer),
            endBlock = parent(range.endContainer);
          const prefix = document.createRange();
          prefix.selectNodeContents(block);
          prefix.setEnd(range.startContainer, range.startOffset);
          const tail = document.createRange();
          tail.selectNodeContents(block);
          tail.setEnd(range.endContainer, range.endOffset);
          const n = performance.getEntriesByType('navigation')[0];
          return {
            block: block.dataset.sourceBlock,
            last: endBlock.dataset.sourceBlock,
            begin: [...prefix.toString()].length,
            end: [...tail.toString()].length,
            quote: range.toString(),
            blocks: document.querySelectorAll('[data-source-block]').length,
            html: n.decodedBodySize,
            ttfb: Math.round(n.responseStart - n.requestStart)
          };
        });
        const elapsed = Math.round(performance.now() - start),
          endWall = Date.now();
        const digest = createHash('sha256').update(observation.quote).digest('hex');
        assert.deepEqual([observation.block, observation.last, observation.begin, observation.end, digest],
          [full.anchor, full.anchor, full.begin, full.end, full.quote_hash]);
        const id = await (await response).headerValue('x-metis-request-id');
        if (write) {
          await role.click();
          // Wait for the real durable writer, then verify the exact persisted core.
          let aid = null,
            verified = false;
          for (let i = 0; i < 100; i++) {
            aid = new URL(p.url()).searchParams.get('annotation');
            if (aid) {
              const saved = await call('/fixture/saved?aid=' + aid);
              if (saved.ranges.some(row => row.role === 'core' && row.block === full.anchor && row.begin === full.begin && row.end === full.end && row.quote_hash === digest)) {
                verified = true;
                break;
              }
            }
            await new Promise(resolve => setTimeout(resolve, 80));
          }
          assert.ok(verified, 'de echte rollenkeuze moet als exact kernbereik opgeslagen zijn');
          log({
            kind: 'real_write',
            n: full.n,
            role: 'core',
            verified
          });
          if (full.telemetry) {
            const marks = (await call('/fixture/telemetry')).filter(row => timed.has(row.id));
            assert.ok(marks.length >= 1, 'succesvolle bediening moet een echte klikmeting opleveren');
            for (const mark of marks) {
              assert.ok(mark.selectable_ms >= 0 && mark.first_selection_ms >= mark.selectable_ms);
              assert.equal(mark.opening, 'prepared');
            }
            log({
              kind: 'telemetry',
              matched: marks.length,
              opening: marks[0].opening,
              selectable_ms: marks[0].selectable_ms,
              first_selection_ms: marks[0].first_selection_ms
            });
          }
        }
        let overlap = null,
          extractOverlap = null;
        if (other) {
          await job;
          const period = await call('/fixture/interval?wait=done&sid=' + other);
          if ('prepared' in period) assert.equal(period.prepared, true);
          assert.ok(period.execute_start <= period._extract_start && period.execute_finish >= period._extract_finish);
          overlap = Math.max(0, Math.min(endWall, period.execute_finish) - Math.max(startWall, period.execute_start));
          extractOverlap = Math.max(0, Math.min(endWall, period._extract_finish) - Math.max(startWall, period._extract_start));
          assert.ok(overlap > 0, 'de interval van de echte voorbereiding moet overlappen met de klik');
        }
        log({
          kind: write ? 'write_sample' : index < 0 ? 'warmup' : 'trial',
          n: full.n,
          cache,
          busy,
          index,
          elapsed,
          id,
          html: observation.html,
          blocks: observation.blocks,
          ttfb: observation.ttfb,
          overlap,
          extractOverlap,
          anchor_verified: true
        });
      } finally {
        await p.close({
          runBeforeUnload: false
        });
        if (workerPage) await workerPage.close({
          runBeforeUnload: false
        });
      }
    }
    await trial('warm', false, -1);
    for (const state of modes) {
      const busy = state === 'busy';
      for (let index = 0; index < count; index++) {
        const cacheOrder = index % 2 === 0 ? ['cold', 'warm'] : ['warm', 'cold'];
        for (const cache of cacheOrder) await trial(cache, busy, index);
      }
      const end = await call('/fixture/state');
      assert.equal(end.visible, full.n + 1);
      assert.equal(end.formed, full.n);
      assert.deepEqual(end.counters, full.counters, 'heropeningen mogen de bewaarde atomische set, bouw en extracties niet wijzigen');
      log({
        kind: 'stable',
        n: full.n,
        state,
        counters: end.counters
      });
    }
    if (process.env.CLICK_WRITE !== '0') await trial('warm', false, count, true);
  } finally {
    await browser.close();
  }
})().catch(err => {
  console.error(err.name + ': ' + err.message.split('Call log:')[0].slice(0, 500));
  process.exitCode = 1;
});
