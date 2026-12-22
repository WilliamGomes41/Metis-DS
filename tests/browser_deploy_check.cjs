// Nox's deploy check in a real browser: all main pages pass on a healthy
// console, injected faults are named per page, and no authority row changes.
const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE);
const fs=require('node:fs');
const {withBrowserEvidence}=require('./browser_evidence.cjs');
(async()=>{
  const base=process.env.METIS_BROWSER_BASE;
  const directory=process.env.METIS_BROWSER_OUTPUT;
  await withBrowserEvidence(chromium, {base, output:directory, label:'deploy-check',
    launchOptions:{headless:true,executablePath:process.env.METIS_BROWSER_EXECUTABLE}}, async ({newContext})=>{
    const post=(path,body)=>fetch(base+path,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)});
    const manifest=await (await fetch(base+'/browser-manifest')).json();
    const before=await (await fetch(base+'/browser-domain-state')).json();
    const results={};
    const run=async(page)=>{
      await page.getByRole('button',{name:"Controleer alle pagina's",exact:true}).click();
      await page.getByRole('button',{name:'Kopieer uitslag'}).waitFor({state:'attached',timeout:120000});
      return page.locator('[data-deploy-page]').evaluateAll(nodes=>nodes.map(n=>({path:n.dataset.deployPage,result:n.dataset.deployResult,text:n.textContent})));
    };
    const copiedText=async page=>{
      await page.evaluate(()=>{window.__copiedDeploy='';navigator.clipboard.writeText=async text=>{window.__copiedDeploy=text;};});
      await page.getByRole('button',{name:'Kopieer uitslag'}).click();
      return page.evaluate(()=>window.__copiedDeploy);
    };
    for(const username of [manifest.author, manifest.reviewer]){
      const context=await newContext({},true);
      const page=await context.newPage();
      const errors=[];
      page.on('pageerror',e=>errors.push(String(e)));
      await page.goto(base+'/login');
      await page.locator('[name=username]').fill(username);
      await page.locator('[name=password]').fill(manifest.password);
      await Promise.all([page.waitForURL(base+'/'),page.locator('button[type=submit]').click()]);
      await post('/browser-faults',{});
      let releaseNotices;
      let noticeRequests=0;
      const gate=new Promise(resolve=>{releaseNotices=resolve;});
      await page.route('**/raad/meldingen',async route=>{noticeRequests++;await gate;await route.continue();});
      const noticesStarted=page.waitForRequest(request=>request.url().endsWith('/raad/meldingen'));
      await page.getByRole('button',{name:/Open Nox/}).click();
      await noticesStarted;
      await page.getByRole('button',{name:'Sluit Nox'}).click();
      await page.getByRole('button',{name:/Open Nox/}).click();
      await page.locator('.care-panel').waitFor();
      await page.evaluate(()=>new Promise(requestAnimationFrame));
      if(noticeRequests!==1)throw Error('reopening Nox duplicated its in-flight notices request');
      const noticesFinished=page.waitForResponse(response=>response.url().endsWith('/raad/meldingen'));
      releaseNotices();
      await noticesFinished;
      await page.unroute('**/raad/meldingen');
      if(await page.evaluate(()=>sessionStorage.getItem('metis-care-notices'))!==null)
        throw Error('protected notices persisted in session storage');
      // Missing processing access must not display a candidate count/unknown count.
      await page.getByRole('button',{name:'Sluit Nox'}).click();
      await page.route('**/raad/meldingen',route=>route.fulfill({json:{complete:true,next_offset:null,documents:[{
        snapshot_id:'publisher-fixture',title:'Publisher-only notice',processing_access:false,
        processing_blocked:true,blocked:null,reasons:[],telemetry:{errors:0}}]}}));
      await page.getByRole('button',{name:/Open Nox/}).click();
      const publisherNotice=page.getByRole('link',{name:'Publisher-only notice'}).locator('..');
      await publisherNotice.waitFor();
      const publisherText=await publisherNotice.textContent();
      if(!publisherText.includes('opgeslagen verwerkingsblokkade')||publisherText.includes('kandidaten'))
        throw Error('publisher notice exposed unavailable processing details: '+publisherText);
      await page.unroute('**/raad/meldingen');
      const healthy=await run(page);
      const paths=healthy.map(r=>r.path);
      for(const expected of ['/ingest','/source-selection','/review','/publish','/tree','/settings','/inzicht'])
        if(!paths.includes(expected))throw Error(username+' missing page '+expected+': '+JSON.stringify(paths));
      results[username]={healthy};
      if(username===manifest.author){
        const insightContext=await newContext({storageState:await page.context().storageState()});
        const insight=await insightContext.newPage();
        await insight.route('**/inzicht/api/documents?*',route=>route.fulfill({json:{documents:[],
          total:null,offset:0,limit:200,next_offset:null,telemetry_partial:false,metadata_partial:true}}));
        await insight.goto(base+'/inzicht?tab=documenten');
        await insight.waitForFunction(()=>document.querySelector('#d-status')?.textContent.includes('documentoverzicht onvolledig'));
        const text=await insight.locator('#d-status').textContent();
        if(text.includes('0 van 0'))throw Error('partial metadata claimed a complete empty document list');
        await insightContext.close();
      }

      // Playwright also reports errors from frames; the healthy pass must have none.
      if(errors.length)throw Error('page errors on a healthy console: '+errors.join('; '));
      if(username===manifest.reviewer){
        // A role refusal is reported as not checked, never as a deploy fault.
        const copy=await copiedText(page);
        if(!copy.split('\n').some(line=>line.startsWith('NIET')&&line.includes('/publish')))throw Error('access refusal copied as checked');
        const refused=healthy.filter(r=>r.result!=='ok');
        if(refused.length!==1||refused[0].path!=='/publish'||refused[0].result!=='skipped')
          throw Error('reviewer role refusal misreported: '+JSON.stringify(healthy));
      }
      if(username===manifest.author){
        if(healthy.some(r=>r.result!=='ok'))throw Error('healthy console reported a problem: '+JSON.stringify(healthy));
        await page.screenshot({path:directory+'/deploy-check-healthy.png'});
        await post('/browser-faults',{'/tree':'status','/publish':'banner','/review':'script','/settings':'redirect'});
        const faulty=await run(page);
        const byPath=Object.fromEntries(faulty.map(r=>[r.path,r]));
        const expect=(path,needle)=>{ if(byPath[path].result!=='problem'||!byPath[path].text.includes(needle))throw Error(path+' not reported: '+JSON.stringify(byPath[path])); };
        expect('/tree','foutstatus 500');
        const faultEvidence = await page.evaluate(()=>JSON.parse(sessionStorage.getItem('metis-care-deploy-check')).rows.find(row=>row.path==='/publish'));
        if(faultEvidence.code!=='fixture_failure'||faultEvidence.reference!=='req-fixture'||faultEvidence.verdict!=='fail'||faultEvidence.diagnosis.verdict!=='fail')throw Error('failure correlation missing');
        const technicalEvidence=page.locator('.care-disclosure').filter({has:page.locator('pre')}).locator('pre').filter({hasText:'fixture_failure'});
        if(await technicalEvidence.count()!==1||!await technicalEvidence.isHidden())
          throw Error('technical evidence is missing or not disclosed progressively');
        expect('/review','1 scriptfout');
        expect('/settings','stuurt door naar /');
        if(faulty.filter(r=>r.result!=='ok').length!==4)throw Error('unexpected failures: '+JSON.stringify(faulty));
        await page.locator('[data-deploy-page]').last().scrollIntoViewIfNeeded();
        await page.screenshot({path:directory+'/deploy-check-faults.png'});
        // The result survives reopening the panel in the same tab.
        await page.reload();
        if(await page.locator('[data-deploy-page]').count()!==faulty.length)throw Error('result not retained after reload');
        results[username].faulty=faulty;
        const copied=await page.evaluate(()=>JSON.parse(sessionStorage.getItem('metis-care-deploy-check')));
        if(copied.rows.length!==faulty.length)throw Error('stored result incomplete');
        // A valid empty inventory passes; partial and hung data never pass.
        for (const [fault, expected] of [['empty','ok'],['partial','problem'],['pending','problem'],['unauth','skipped']]) {
          await post('/browser-faults', {'/inzicht/api/documents':fault});
          const row = (await run(page)).find(r=>r.path==='/inzicht');
          if(row.result!==expected) throw Error(fault+' inventory misreported: '+JSON.stringify(row));
          const stored = await page.evaluate(()=>JSON.parse(sessionStorage.getItem('metis-care-deploy-check')));
          const observation = stored.rows.find(r=>r.path==='/inzicht');
          if(fault==='pending' && !(await copiedText(page)).split('\n').some(line=>line.startsWith('ONBEKEND')&&line.includes('/inzicht')))throw Error('incomplete check copied as known fault or pass');
          if(fault==='pending' && (observation.verdict!=='not_established' || observation.diagnosis.request.state!=='pending'))
            throw Error('pending data lacks bounded diagnosis: '+JSON.stringify(observation));
        }
        // Keyboard focus, disclosure, and a bounded mobile layout.
        await page.setViewportSize({width:390,height:844});
        await page.locator('.care-panel').evaluate(node=>{node.scrollTop=0;});
        await page.screenshot({path:directory+'/raad-mobile.png'});
        const bounds=await page.locator('.care-panel').boundingBox();
        if(bounds.x<0 || bounds.x+bounds.width>390 || bounds.y<0)throw Error('Nox outside mobile viewport');
        await page.keyboard.press('Escape');
        if(!await page.getByRole('button',{name:/Open Nox/}).evaluate(node=>node===document.activeElement))throw Error('focus not returned');
        await page.keyboard.press('Enter');
        if(!await page.getByRole('button',{name:'Sluit Nox'}).evaluate(node=>node===document.activeElement))throw Error('focus not placed');
        await page.keyboard.press('Tab');
        if(!await page.locator('.care-panel').evaluate(node=>node.contains(document.activeElement)))throw Error('panel keyboard navigation failed');
        await page.screenshot({path:directory+'/raad-keyboard.png'});
        await page.setViewportSize({width:1280,height:720});
        // An expired session stops the run at the first sign-in redirect.
        await post('/browser-faults',{'/ingest':'signin'});
        const signin=await run(page);
        if(signin.length!==1||signin[0].path!=='/ingest'||!signin[0].text.includes('aanmelden'))
          throw Error('sign-in redirect not reported or run not stopped: '+JSON.stringify(signin));
        results[username].signin=signin;
        // A publisher refused with publisher_role_required is a fault, not a skip.
        await post('/browser-faults',{'/publish':'role'});
        const role=(await run(page)).find(r=>r.path==='/publish');
        if(role.result!=='problem'||!await page.evaluate(()=>JSON.parse(sessionStorage.getItem('metis-care-deploy-check')).rows.some(row=>row.path==='/publish'&&row.code==='publisher_role_required')))throw Error('own role refusal hidden: '+JSON.stringify(role));
        // Closing and reopening Nox during a run keeps one run and shows its result.
        await post('/browser-faults',{});
        await page.getByRole('button',{name:"Controleer alle pagina's",exact:true}).click();
        // The probe frame is off screen and invisible while it loads a page.
        const frameStyle=await page.locator('iframe.care-probe').evaluate(f=>{const c=getComputedStyle(f);return {visibility:c.visibility,left:parseInt(c.left)};});
        if(frameStyle.visibility!=='hidden'||frameStyle.left>-1000)throw Error('probe frame visible: '+JSON.stringify(frameStyle));
        await page.getByRole('button',{name:'Sluit Nox'}).click();
        await page.getByRole('button',{name:/Open Nox/}).click();
        await page.locator('.care-panel').waitFor();
        if(!await page.getByRole('button',{name:"Controleer alle pagina's",exact:true}).isDisabled())throw Error('second run possible while running');
        await page.getByRole('button',{name:'Kopieer uitslag'}).waitFor({timeout:120000});
        if(await page.locator('[data-deploy-page]').count()!==healthy.length)throw Error('reopened panel missed the result');
                await post('/browser-faults',{'/ingest':'unauth'});
        const unauth=await run(page);
        if(unauth.length!==1||!unauth[0].text.includes('aanmelden'))
          throw Error('local session expiry not reported or run not stopped: '+JSON.stringify(unauth));
        await post('/browser-faults',{});
        // A legacy shell-only success is not evidence of task readiness.
        await page.evaluate(()=>sessionStorage.setItem('metis-care-deploy-check', JSON.stringify({
          who:document.querySelector('header.topbar .who').textContent,
          rows:[{path:'/',label:'Mijn werk',ok:true}], at:new Date().toISOString()})));
        await page.reload();
        if(await page.locator('[data-deploy-page]').count())throw Error('legacy shell-only result presented as usability');
        // Another account in the same tab never sees this account's stored run.
        await page.getByRole('button',{name:'Uitloggen'}).click();
        await page.goto(base+'/login');
        await page.locator('[name=username]').fill(manifest.reviewer);
        await page.locator('[name=password]').fill(manifest.password);
        await Promise.all([page.waitForURL(base+'/'),page.locator('button[type=submit]').click()]);
        if(await page.locator('[data-care-body]').isHidden())await page.getByRole('button',{name:/Open Nox/}).click();
        await page.getByRole('heading',{name:'Controle na deploy'}).waitFor();
        if(await page.locator('[data-deploy-page]').count())throw Error('previous account result shown');
      }
      if(await page.locator('iframe.care-probe').count())throw Error('probe frame left behind');
      await page.close();
    }
    const after=await (await fetch(base+'/browser-domain-state')).json();
    if(before.sha256!==after.sha256)throw Error('deploy check changed domain authority');
    fs.writeFileSync(directory+'/deploy-check-result.json',JSON.stringify({...results,domainUnchanged:true},null,2));
  });
})().catch(error=>{console.error(error);process.exit(1);});
