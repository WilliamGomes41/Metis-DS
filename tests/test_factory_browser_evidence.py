"""Integration checks using the existing PostgreSQL-backed Nox workplaces."""

import pytest

from src.settings import view_check
from tests.test_nox_diagnostics import browser, case, read, start  # noqa: F401
from tests.test_nox_explain import workplace as explanation  # noqa: F401
from tests.test_nox_practice import workplace as practice  # noqa: F401
from tests.test_nox_shell import check

pytestmark = pytest.mark.browser


# release-control-evidence: scope/belofte - wait for the requested card and revision.
def test_wait_for_bound_card(explanation):
    check(explanation, 'bound_card')


# release-control-evidence: slop - a hidden matching heading cannot receive visible focus.
def test_verify_visible_focus(explanation):
    check(explanation, 'focus')


# release-control-evidence: toegang - revoke the actual reviewer's role mid-session.
def test_distinguish_history_from_start(case, browser, monkeypatch):
    app, client, query, author, reviewer = case
    service, run = browser
    assert start(client, read(client, query)['form'], service.config.origin).status_code == 303
    job, token = service.store.claim()
    assert service.store.finish(job['id'], job['attempt'], token,
                                {'checks': [{'verdict': 'pass'}], 'reason': 'completed'})
    state = app.state.operations_kernel
    context = view_check.context

    def unsupported(*args, **kwargs):
        context(*args, **kwargs)  # Keep the real authorization and attempt checks.
        raise ValueError('scenario_not_supported')

    monkeypatch.setattr(view_check, 'context', unsupported)

    @app.post('/browser-revoke-review')
    def revoke():
        state.assign_roles(actor_id=author, account_id=reviewer, roles=('researcher',))
        return True

    try:
        run('history', job['id'])
        assert read(client, query) == {'available': False, 'reason': 'not_named_reviewer'}
        assert [row['id'] for row in service.store.history(query['document'])] == [job['id']]
    finally:
        state.assign_roles(actor_id=author, account_id=reviewer, roles=('reviewer',))


# release-control-evidence: releasebewijs - both captures must come from this Chromium session.
def test_require_real_browser_result(practice, tmp_path):
    root, env = practice
    check((root, dict(env, METIS_BROWSER_OUTPUT=str(tmp_path))), 'practice_evidence')
    before, after = [(tmp_path / f'{stage}.png').read_bytes() for stage in ('before', 'after')]
    assert all(image.startswith(b'\x89PNG\r\n\x1a\n') for image in (before, after))
    assert before != after
