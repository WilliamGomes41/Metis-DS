(() => {
  const history = document.getElementById('annotation-build-history');
  if (history) {
    const wide = window.matchMedia('(min-width: 760px)');
    const placeHistory = () => { history.open = wide.matches; };
    wide.addEventListener('change', placeHistory);
    placeHistory();
  }

  const status = document.getElementById('annotation-build-status');
  if (status?.dataset.buildState !== 'running') return;

  const timing = document.getElementById('annotation-build-timing');
  const feedback = document.getElementById('annotation-build-feedback');
  const steps = document.querySelectorAll('[data-build-step]');
  const attempt = new URL(status.dataset.statusUrl, window.location.href).searchParams.get('attempt');
  const stepLabels = {complete: 'Afgerond', working: 'In uitvoering', open: 'Nog niet bevestigd'};

  async function refresh() {
    let updated = false;
    try {
      const response = await fetch(status.dataset.statusUrl, {cache: 'no-store'});
      if (response.ok) {
        const result = await response.json();
        updated = result.attempt_id === attempt;
        if (updated && result.state !== 'running') {
          window.location.reload();
          return;
        }
        if (updated) {
          if (status.textContent !== result.message) status.textContent = result.message;
          if (result.wait_seconds !== null) {
            timing.textContent = ` · Wachttijd ${result.wait_seconds} s · Actieve bouwtijd ${result.active_seconds} s`;
          } else {
            timing.textContent = result.duration_seconds === null ? '' : ` · Sinds indienen ${result.duration_seconds} s`;
          }
          for (const step of steps) {
            const number = Number(step.dataset.buildStep);
            let state = 'open';
            if (number <= result.completed_steps) state = 'complete';
            else if (result.working_steps.includes(number)) state = 'working';
            if (step.dataset.stepState === state) continue;
            step.dataset.stepState = state;
            step.querySelector('[data-step-label]').textContent = ` · ${stepLabels[state]}`;
          }
        }
      }
    } catch (_) {
      // Keep showing the last confirmed status until the next refresh succeeds.
    }
    if (feedback.hidden !== updated) {
      feedback.textContent = updated ? '' : 'Verversen lukt tijdelijk niet. De laatst bekende status blijft zichtbaar.';
      feedback.hidden = updated;
    }
    setTimeout(refresh, 2000);
  }
  setTimeout(refresh, 2000);
})();
