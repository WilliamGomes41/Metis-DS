"""Execute the retained #888 evidence harness in the normal native test suite.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from pathlib import Path
import os
import runpy
import pytest


@pytest.fixture(autouse=True)
def native_case_inventory(request, tmp_path, monkeypatch):
    """A timed-out fixture/case remains in the artifact; JUnit owns the verdict."""
    import json
    if not os.environ.get('REVIEW_PROOF_OUTPUT'):
        monkeypatch.setenv('REVIEW_PROOF_OUTPUT', str(tmp_path / 'post-proof.json'))
    path = Path(os.environ['REVIEW_PROOF_OUTPUT']).with_suffix('.tests.json')
    rows = json.loads(path.read_text()) if path.exists() else []
    index = len(rows)
    rows.append({'case': 'test_progress', 'test': request.node.name, 'state': 'started'})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, indent=2) + '\n')
    yield
    rows = json.loads(path.read_text())
    rows[index]['state'] = 'finished'  # Not a pass claim; failure/skip comes from JUnit.
    path.write_text(json.dumps(rows, indent=2) + '\n')


def completion_probe(tmp_path, monkeypatch, name, *args):
    harness = Path(__file__).resolve().parents[1] / 'evidence/review-integrated-888/completion_902.py'
    namespace = runpy.run_path(str(harness))
    if not os.environ.get('REVIEW_PROOF_OUTPUT'):
        monkeypatch.setenv('REVIEW_PROOF_OUTPUT', str(tmp_path / 'completion.json'))
    namespace[name](*args)


@pytest.mark.parametrize('profile', ['initial', 'history', 'history_incomplete'])
def test_native_post_baseline(tmp_path, production_console, production_app, monkeypatch, profile):
    # Keep one scenario owner: the opt-in multi-size harness also serves CI.
    harness = Path(__file__).resolve().parents[1] / 'evidence/review-integrated-888/benchmark.py'
    namespace = runpy.run_path(str(harness))
    if profile == 'history_incomplete':
        # The provider rejects SECOND only at the start of its own task.
        from tests import test_review_formation_problems as fixture
        receive = fixture.received

        def separate_task(*args, source_html, **options):
            paragraph = f"<p>{fixture.SECOND}</p>".encode()
            assert source_html.count(paragraph) == 1
            source_html = source_html.replace(paragraph, b"<h1>Controle</h1>" + paragraph + b"<h1>Overige</h1>")
            return receive(*args, source_html=source_html, **options)

        monkeypatch.setattr(fixture, "received", separate_task)
    if not os.environ.get('REVIEW_PROOF_OUTPUT'):
        monkeypatch.setenv('REVIEW_PROOF_OUTPUT', str(tmp_path / 'post-baseline.json'))
    namespace['test_native_task_v1_review'](
        tmp_path, production_console, production_app, monkeypatch, profile == 'history_incomplete',
        size=20, history_depth=0 if profile == 'initial' else 4)


@pytest.mark.parametrize('incomplete', [False, True])
def test_native_task_v1_post(tmp_path, production_console, production_app, monkeypatch, incomplete):
    harness = Path(__file__).resolve().parents[1] / 'evidence/review-integrated-888/benchmark.py'
    namespace = runpy.run_path(str(harness))
    if not os.environ.get('REVIEW_PROOF_OUTPUT'):
        monkeypatch.setenv('REVIEW_PROOF_OUTPUT', str(tmp_path / 'task-v1-post.json'))
    namespace['test_native_task_v1_review'](
        tmp_path, production_console, production_app, monkeypatch, incomplete)


@pytest.mark.parametrize('fault', ['binding', 'commit'])
def test_native_task_v1_rollback(tmp_path, production_console, production_app, monkeypatch, fault):
    harness = Path(__file__).resolve().parents[1] / 'evidence/review-integrated-888/benchmark.py'
    namespace = runpy.run_path(str(harness))
    if not os.environ.get('REVIEW_PROOF_OUTPUT'):
        monkeypatch.setenv('REVIEW_PROOF_OUTPUT', str(tmp_path / 'task-v1-rollback.json'))
    namespace['test_native_task_v1_review'](
        tmp_path, production_console, production_app, monkeypatch, False, fault=fault)


@pytest.mark.parametrize('dependency', ['role', 'context'])
def test_native_task_v1_dependencies(tmp_path, production_console, production_app, monkeypatch, dependency):
    harness = Path(__file__).resolve().parents[1] / 'evidence/review-integrated-888/benchmark.py'
    namespace = runpy.run_path(str(harness))
    if not os.environ.get('REVIEW_PROOF_OUTPUT'):
        monkeypatch.setenv('REVIEW_PROOF_OUTPUT', str(tmp_path / 'task-v1-dependencies.json'))
    namespace['test_native_task_v1_review'](
        tmp_path, production_console, production_app, monkeypatch, False, dependency=dependency)


@pytest.mark.parametrize('storage', ['task-v1'])
def test_native_binding_only(tmp_path, production_console, production_app, monkeypatch, storage):
    completion_probe(tmp_path, monkeypatch, 'binding_only',
        tmp_path, production_console, production_app, monkeypatch, storage)


@pytest.mark.parametrize('decision', ['reject', 'revise', 'later'])
def test_native_decision_retry(tmp_path, production_console, production_app, monkeypatch, decision):
    completion_probe(tmp_path, monkeypatch, 'decision_retry',
        tmp_path, production_console, production_app, monkeypatch, decision)


def test_native_context_retarget(tmp_path, production_console, monkeypatch):
    completion_probe(tmp_path, monkeypatch, 'context_retarget', tmp_path, production_console, monkeypatch)


@pytest.mark.parametrize('with_binding', [False, True])
def test_native_context_single_lock_cycle(tmp_path, production_console, monkeypatch, with_binding):
    completion_probe(tmp_path, monkeypatch, 'context_lock_cycle', tmp_path, production_console, monkeypatch, with_binding)


@pytest.mark.parametrize('size', [32, 128])
def test_native_task_v1_scale(tmp_path, production_console, production_app, monkeypatch, size):
    harness = Path(__file__).resolve().parents[1] / 'evidence/review-integrated-888/benchmark.py'
    namespace = runpy.run_path(str(harness))
    if not os.environ.get('REVIEW_PROOF_OUTPUT'):
        monkeypatch.setenv('REVIEW_PROOF_OUTPUT', str(tmp_path / 'task-v1-scale.json'))
    namespace['test_native_task_v1_review'](tmp_path, production_console, production_app,
        monkeypatch, False, size=size, history_depth=2)
