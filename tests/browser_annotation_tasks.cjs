// Public guided UI actions shared by native browser regressions.
const assert=require('node:assert/strict');
// Select real source DOM text; field-binding workflows use the same capture
// boundary as keyboard/mouse selection, without a duplicate textarea.
async function selectText(page,source,text) {
 await source.evaluate((node,text)=>{
  const start=node.textContent.indexOf(text);
  if(start<0) throw Error('Requested words are absent from this source block');
  const point=position=>{
   const walker=document.createTreeWalker(node,NodeFilter.SHOW_TEXT);let child;
   while((child=walker.nextNode())) {if(position<=child.length)return [child,position];position-=child.length;}
   throw Error('Source selection is outside the block');
  };
  const a=point(start),b=point(start+text.length),range=document.createRange();
  range.setStart(a[0],a[1]);range.setEnd(b[0],b[1]);
  const selection=getSelection();selection.removeAllRanges();selection.addRange(range);
  node.dispatchEvent(new KeyboardEvent('keyup',{key:'Shift',bubbles:true}));
 },text);
}
module.exports.selectText=selectText;

// Besluit William 2026-11-15: text is added in one way, with the menu next to the selection.
async function choose(page,kind) {
 const menu=page.locator('#annotation-selection-menu');
 if(['population','scope','condition'].includes(kind) && !await menu.locator('#annotation-application-choices').isVisible())
  await menu.getByRole('button',{name:/^Toepass(?:ing|elijkheid)$/}).click();
 await menu.locator('button[data-add='+kind+']').click();
}
async function addAs(page,source,text,kind) {await selectText(page,source,text);await choose(page,kind);}
module.exports.choose=choose;
module.exports.addAs=addAs;

// On a failed proof, write what the card showed, so a CI-only failure can be read from the log.
async function describeCard(page) {
  if(!page || page.isClosed()) return;
  try {
    const state=await page.evaluate(()=>{
      const text=id=>document.getElementById(id)?.innerText ?? null;
      const kind=document.getElementById('annotation-simple-type-select');
      return {url:location.href,status:text('annotation-status'),simpleStatus:text('annotation-simple-status'),
        notes:text('annotation-simple-notes'),rows:text('annotation-simple-rows'),
        inputsDisabled:document.getElementById('annotation-editor-inputs')?.disabled ?? null,
        kind:kind ? {value:kind.value,disabled:kind.disabled} : null,
        ready:document.getElementById('annotation-ready') ? {disabled:document.getElementById('annotation-ready').disabled} : null};
    });
    console.error('CARD STATE '+JSON.stringify(state));
  } catch(error) {console.error('CARD STATE unavailable: '+error.message);}
}
module.exports.describeCard=describeCard;

module.exports.openGuideline = async function openGuideline(page, source, core, title='Huidzorg') {
  const base=process.env.METIS_BROWSER_BASE;
  const account = await (await fetch(base + '/browser-manifest')).json();
  await page.goto(base + '/login');
  await page.locator('[name=username]').fill(account.username);
  await page.locator('[name=password]').fill(account.password);
  await page.locator('button[type=submit]').click();
  await page.waitForURL(url => url.pathname !== '/login');
  await page.goto(base + '/ingest');
  const html = '<html><body><h1>' + title + '</h1><h2>Doelgroep</h2><p>' + source.population +
    '</p><h2>Setting</h2><p>' + source.scope + '</p><h2>Afbakening</h2><p>' +
    source.exception + '</p><h2>Aanbevelingen</h2><p>' + core + '</p></body></html>';
  await page.locator('[name=file]').setInputFiles({
    name: 'richtlijn.html', mimeType: 'text/html', buffer: Buffer.from(html),
  });
  const metadata = {title, version: '1', date: '2026-12-03', family: 'test'};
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
};

// Complete the real first step in card tests whose sources have no general metadata.
module.exports.reviewGuideline = async function(page) {
  for(const role of ['population','scope','exception']) {
    const field=page.locator('[data-document-field='+role+']');
    await field.waitFor();
    if(await field.getAttribute('data-reviewed')===null)
      await field.locator('[data-document-absent]').click();
  }
  await page.locator('#annotation-document-next:enabled').click();
  await page.locator('#annotation-question').waitFor();
};
