'use strict';
const key='finish:'+document.querySelector('main').dataset.version;
const all=selector=>Array.from(document.querySelectorAll(selector));
history.scrollRestoration='manual';

function remember(target) {
  const row=target.closest('.statement,.repair');
  const group=row?.closest('.group');
  const anchor=row || target;
  const data={
    open:all('details[open]').map(node=>node.id),
    expanded:all('.group').filter(node=>!node.querySelector('.more')).map(node=>node.id),
    group:group?.id, index:group ? Array.from(group.querySelectorAll('.statement')).indexOf(row) : 0,
    row:row?.id, top:anchor.getBoundingClientRect().top, scroll:scrollY
  };
  try {sessionStorage.setItem(key,JSON.stringify(data));} catch {}
}

function restore() {
  let data;
  try {
    data=JSON.parse(sessionStorage.getItem(key));
    sessionStorage.removeItem(key);
  } catch {}
  if(!data) return;
  for(const id of data.expanded) document.getElementById(id)?.querySelector('.more')?.remove();
  for(const id of data.open) {
    const row=document.getElementById(id);
    if(!row) continue;
    row.open=true;
    if(row.matches('.statement')) {
      row.parentElement.open=true;
      if(!row.getClientRects().length) row.parentElement.querySelector('.more')?.remove();
    }
  }
  const group=document.getElementById(data.group);
  const rows=group?.querySelectorAll('.statement');
  const row=document.getElementById(data.row) || rows?.[Math.min(data.index,rows.length-1)] || group;
  if(row) {
    row.querySelector('summary')?.focus({preventScroll:true});
    scrollBy(0,row.getBoundingClientRect().top-data.top);
  } else scrollTo(0,data.scroll);
}

for(const button of all('.more')) button.onclick=()=>{
  const next=button.nextElementSibling;
  button.remove();
  next.querySelector('summary').focus();
};
document.addEventListener('click',event=>{
  const link=event.target.closest('a');
  if(link) remember(link);
});
document.addEventListener('submit',event=>{
  const button=event.target.querySelector('button');
  if(button.disabled) event.preventDefault();
  else if(!button.name) button.disabled=true;
});
window.addEventListener('pageshow',event=>{
  if(event.persisted) location.reload();
  else restore();
});
