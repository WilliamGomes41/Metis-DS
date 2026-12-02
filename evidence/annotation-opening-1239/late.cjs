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
const call = async (path, method = 'GET') => {
  const r = await fetch(base + path, {
    method,
    signal: AbortSignal.timeout(120000)
  });
  if (!r.ok) throw Error('fixture ' + r.status);
  return r.json();
};
(async () => {
  const m = await call('/fixture/build-late', 'POST'),
    browser = await chromium.launch({
      executablePath: process.env.METIS_BROWSER_EXECUTABLE || undefined
    });
  try {
    const c = await browser.newContext({
        viewport: {
          width: 1440,
          height: 1000
        }
      }),
      p = await c.newPage();
    const writes = [];
    p.on('request', r => {
      if (r.method() === 'POST' && new URL(r.url()).pathname === '/annotations/api') writes.push(r.postDataJSON().command_id)
    });
    await p.goto(base + '/login');
    await p.locator('[name=username]').fill('witness');
    await p.locator('[name=password]').fill(process.env.FIXTURE_PASSWORD);
    await Promise.all([p.waitForURL(u => u.pathname != '/login'), p.locator('button[type=submit]').click()]);
    const review = '/review?' + new URLSearchParams({
      document: m.target,
      object: m.object
    });
    await p.goto(base + review);
    const link = p.getByRole('link', {
      name: 'Aanpassen in de kaart',
      exact: true
    });
    await link.waitFor();
    const beforeClick = await call('/fixture/state');
    const t = performance.now(),
      startWall = Date.now();
    await link.click();
    const mark = p.locator('[data-source-block="' + m.block + '"] mark[data-current=true][data-role=core]').first();
    await mark.waitFor();
    const quote = await mark.textContent();
    const positions = await mark.evaluate(el => {
      const block = el.closest('[data-source-block]'),
        before = document.createRange(),
        through = document.createRange();
      before.selectNodeContents(block);
      before.setEndBefore(el);
      through.selectNodeContents(block);
      through.setEndAfter(el);
      return {
        begin: [...before.toString()].length,
        end: [...through.toString()].length
      };
    });
    assert.deepEqual(positions, {
      begin: m.core.begin,
      end: m.core.end
    });
    assert.equal(createHash('sha256').update(quote).digest('hex'), m.core.quote_hash);
    assert.equal(new URL(p.url()).searchParams.get('annotation'), m.annotation);
    const elapsed = Math.round(performance.now() - t),
      endWall = Date.now();
    await p.waitForLoadState('networkidle');
    const state = await call('/fixture/state'),
      reads = await call('/fixture/original-reads');
    for (const key of ['generation', 'annotations', 'attempts', 'builds', '_extract', 'execute', 'execute_source_selection']) {
      assert.equal(state.counters[key], m.counters[key], key);
      assert.equal(beforeClick.counters[key], m.counters[key], key);
    }
    assert.equal(writes.length, 0);
    const observed = reads.filter(r => r.path && !r.path.startsWith('/fixture/')).map(r => ({
      path: r.path,
      request: r.request,
      phase: r.ms < startWall ? 'before_click' : r.ms <= endWall ? 'click_to_card' : 'after_card'
    }));
    console.log(JSON.stringify({
      kind: 'saved_source_reads',
      n: state.n,
      reviewDelta: beforeClick.counters._verified_source_bytes - m.counters._verified_source_bytes,
      clickAndCheckDelta: state.counters._verified_source_bytes - beforeClick.counters._verified_source_bytes,
      observed
    }));
    console.log(JSON.stringify({
      kind: 'saved_reopen',
      n: state.n,
      elapsed,
      blocks: await p.locator('[data-source-block]').count(),
      exact_original_block: true,
      exact_original_offsets: true,
      exact_original_quote: true,
      human_writes: 0,
      extra_attempts: 0,
      extra_builds: 0,
      extra_extractions: 0
    }));
    // A real explicitly authorized correction on the same built card.
    // Choose an unmarked adjacent paragraph in the same late window, use the actual menu and re-read the native values.
    const neighbor = await p.locator('[data-source-block="' + m.block + '"]').evaluate(spot => {
      const nodes = [...document.querySelectorAll('[data-source-block]')],
        i = nodes.indexOf(spot);
      const options = [...nodes.slice(0, i).reverse(), ...nodes.slice(i + 1)];
      return options.find(el => el.textContent.includes('De kwetsbare huid') && !el.querySelector('mark'))?.dataset.sourceBlock;
    });
    assert.ok(neighbor);
    const block = p.locator('[data-source-block="' + neighbor + '"]');
    await block.focus();
    await p.keyboard.press('Home');
    for (let i = 0; i < 2; i++) await p.keyboard.press('Shift+ArrowRight');
    const role = p.locator('#annotation-selection-menu button[data-add=evidence]');
    await role.waitFor();
    const correctionHash = createHash('sha256').update(await p.evaluate(() => getSelection().toString())).digest('hex');
    await role.click();
    let validated = false;
    for (let i = 0; i < 100; i++) {
      const current = await call('/fixture/saved?aid=' + m.annotation);
      if (current.ranges.some(row => row.role === 'evidence' && row.block === neighbor && row.begin === 0 && row.end === 2 && row.quote_hash === correctionHash)) {
        validated = true;
        break;
      }
      await new Promise(resolve => setTimeout(resolve, 80));
    }
    assert.ok(validated, 'correctie van het bestaande KO moet duurzaam aan haar bronanker gebonden zijn');
    const readsAfter = await call('/fixture/original-reads');
    const onEdit = readsAfter.slice(reads.length).filter(r => r.path && !r.path.startsWith('/fixture/')).map(r => ({
      path: r.path,
      request: r.request
    }));
    console.log(JSON.stringify({
      kind: 'saved_correction',
      n: state.n,
      verified: true,
      role: 'evidence',
      reads: onEdit
    }));
  } finally {
    await browser.close();
  }
})().catch(err => {
  console.error(err.name + ': ' + err.message.split('Call log:')[0].slice(0, 500));
  process.exitCode = 1;
});
