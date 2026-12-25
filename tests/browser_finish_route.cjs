// The guideline action now opens confirmation. Exercise the existing deep link
// separately for regression checks specific to the source-side control panel.
exports.checkSourcePanel=async(page,annotation)=>{
  await page.getByRole('heading',{name:'Annotatie afronden',exact:true}).waitFor();
  const url=new URL(page.url());
  url.searchParams.delete('finish');
  url.searchParams.delete('view');
  if(annotation) url.searchParams.set('annotation',annotation);
  url.hash='annotation-document-check-title';
  await page.goto(url.href);
};
