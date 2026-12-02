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
      modelConfigured: full.model_configured,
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
    assert.equal(full.model_configured, false);
    assert.equal(full.visible, full.n + 1);
    assert.equal(full.formed, full.n);
    assert.equal(full.counters.annotations, 3);
    assert.equal(full.counters.generation, 3);
    const a = await user('worker'),
      b = await user('witness');
    async function closeTab(tab) {
      if (!tab || tab.isClosed()) return;
      const url = tab.url(),
        closing = tab.close({
          runBeforeUnload: false
        });
      let timer;
      try {
        const done = await Promise.race([closing.then(() => true), new Promise(resolve => {
          timer = setTimeout(() => resolve(false), 4000);
        })]);
        if (done) return;
        // Chromium can acknowledge closing a completed tab without retiring it.
        // Retry only the same exact target after the measured interaction has finished.
        const session = await browser.newBrowserCDPSession();
        try {
          const {
            targetInfos
          } = await session.send('Target.getTargets');
          const matches = targetInfos.filter(item => item.type === 'page' && item.url === url);
          assert.ok(matches.length <= 1);
          if (matches.length) await session.send('Target.closeTarget', {
            targetId: matches[0].targetId
          });
        } finally {
          await session.detach();
        }
        log({
          kind: 'tab_cleanup_retry'
        });
        await Promise.race([closing, new Promise((_, reject) => {
          timer = setTimeout(() => reject(Error('Chromium tab cleanup timed out')), 10000);
        })]);
      } finally {
        clearTimeout(timer);
      }
    }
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
        const navigationMs = Math.round(performance.now() - start);
        await p.locator('#annotation-editor-inputs:enabled').waitFor();
        const usableMs = Math.round(performance.now() - start);
        const hit = p.locator('[data-source-block="' + full.anchor + '"]');
        await hit.waitFor({
          timeout: 15000
        });
        await hit.focus();
        const focusMs = Math.round(performance.now() - start);
        await p.keyboard.press('Home');
        // Extend Chromium’s native caret across the fixture’s exact Unicode code points.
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
        // Inspect native Resource Timing only after the independent click clock has stopped.
        const assets = await p.evaluate(() => performance.getEntriesByType('resource').filter(entry => {
          const asset = new URL(entry.name).pathname.split('/').at(-1);
          return ['editor.js', 'binding.mjs'].includes(asset);
        }).map(entry => ({
          asset: new URL(entry.name).pathname.split('/').at(-1),
          initiator: entry.initiatorType,
          start: Math.round(entry.startTime),
          end: Math.round(entry.responseEnd),
          transferred: entry.transferSize
        })));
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
          navigationMs,
          usableMs,
          focusMs,
          assets,
          workerId: other,
          overlap,
          extractOverlap,
          anchor_verified: true
        });
      } finally {
        await closeTab(p);
        await closeTab(workerPage);
      }
    }
    if (process.env.CLICK_PREFILL === '1') {
      const prep = await call('/fixture/prepare-historical', 'POST');
      const pending = {
          checked: 1,
          indexed: 0,
          remaining: 1,
          status: 'pending'
        },
        ready = {
          checked: 1,
          indexed: 0,
          remaining: 0,
          status: 'ready'
        };
      assert.deepEqual(prep.before, pending);
      assert.deepEqual(prep.applied, {
        ...ready,
        indexed: 1
      });
      assert.deepEqual(prep.after, ready);
      assert.deepEqual(prep.repeated, ready);
      for (const method of ['upgrade_legacy', 'prepare_index', 'prepare_annotation_source']) assert.equal(prep.calls[method], 1, method);
      const before = await call('/fixture/state');
      assert.deepEqual(before.counters, full.counters);
      log({
        kind: 'historical_preparation',
        ...prep
      });
      await trial('cold', false, -1);
      const after = await call('/fixture/state'),
        calls = await call('/fixture/historical-work');
      assert.deepEqual(after.counters, before.counters);
      const delta = Object.fromEntries(Object.keys(calls).map(key => [key, calls[key] - prep.calls[key]]));
      for (const method of ['upgrade_legacy', 'prepare_index', 'prepare_annotation_source', 'source_record']) assert.equal(delta[method], 0, method);
      assert.ok(delta.read_blocks > 0);
      log({
        kind: 'first_after_preparation',
        cold_cache: true,
        source_work: delta,
        corpus_unchanged: true,
        extra_attempts: 0,
        extra_builds: 0,
        extra_extractions: 0,
        extra_original_reads: 0
      });
      return;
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
