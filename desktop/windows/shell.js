const byId = (id) => document.getElementById(id);
const form = document.querySelector('form');
const input = byId('metis-url');

function render(state) {
  if (!state) return;
  const openingAddress = state.screen === 'address' && form.hidden;
  form.hidden = state.screen !== 'address';
  byId('loading').hidden = state.screen !== 'loading';
  byId('cancel').hidden = !state.address;
  byId('error').textContent = state.error;
  byId('transparent').setAttribute('aria-pressed', String(state.transparent));
  byId('transparent').disabled = state.screen !== 'metis';
  if (openingAddress || !input.value) input.value = state.address;
  if (openingAddress || state.error) input.focus();
}

window.desktop.onState(render);
for (const id of ['address', 'transparent', 'minimize', 'close', 'cancel']) {
  byId(id).addEventListener('click', async () => render(await window.desktop.command(id)));
}
form.addEventListener('submit', async (event) => {
  event.preventDefault();
  render(await window.desktop.command('open', input.value.trim()));
});
void window.desktop.command('state').then(render);
