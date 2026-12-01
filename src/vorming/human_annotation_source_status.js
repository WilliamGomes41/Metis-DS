(() => {
  const panel = document.getElementById('annotation-preparation');
  const feedback = document.getElementById('preparation-feedback');
  const elapsed = document.getElementById('preparation-elapsed');
  const started = performance.now() - Number(panel.dataset.elapsed) * 1000;
  let delay = 400, timer, pending = false, stopped = false;

  function schedule(wait) {
    clearTimeout(timer);
    if (!document.hidden && !stopped && !pending) timer = setTimeout(refresh, wait);
  }

  async function refresh() {
    pending = true;
    try {
      const response = await fetch(panel.dataset.statusUrl, {cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(10000)});
      if (response.status === 401 || response.status === 403) {
        stopped = true;
        feedback.textContent = 'De sessie of je toegang is gewijzigd. Ververs de status om verder te gaan.';
        return;
      }
      if (!response.ok) throw new Error();
      const status = await response.json();
      if (status.state === 'ready' || status.state === 'stopped') {
        if (document.hidden) return;
        stopped = true;
        location.reload();
        return;
      }
      if (status.state !== 'running') throw new Error();
      if (panel.textContent !== status.message) panel.textContent = status.message;
      const seconds = Math.floor((performance.now() - started) / 1000);
      elapsed.textContent = Math.floor(seconds / 60) + ' min ' + (seconds % 60) + ' sec';
      feedback.textContent = '';
      delay = Math.min(delay * 1.5, 2500);
    } catch {
      feedback.textContent = 'De status is tijdelijk niet beschikbaar. Metis probeert het opnieuw.';
      delay = 5000;
    } finally {
      pending = false;
      schedule(delay);
    }
  }

  document.addEventListener('visibilitychange', () => schedule(0));
  schedule(delay);
})();
