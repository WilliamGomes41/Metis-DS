"""Speech controls in Chromium and a separate, offline audit of provider measurements.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: kwaliteit
# release-control-evidence: beschikbaarheid
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from hashlib import sha256
import io
import json
from pathlib import Path

import pytest

from src.vorming import nox_transcription
from tests.test_browser_deploy_check import browser_server
from tests.test_nox_shell import check

pytestmark = pytest.mark.browser


@pytest.fixture(scope='module')
def workplace(tmp_path_factory):
    yield from browser_server(tmp_path_factory.mktemp('spoken'), 'tests.browser_nox_source_fixture:app')


def test_silent(workplace, monkeypatch):
    # Even an unexpected provider payload must never escape as audio.
    monkeypatch.setenv('OPENAI_API_KEY', 'dummy')

    class Stub:
        def open(self, request, timeout):
            return io.BytesIO(b'{"audio":"discard","text":"Controleer de kaart"}')

    monkeypatch.setattr(nox_transcription, 'build_opener', lambda *_: Stub())
    assert nox_transcription.transcribe(b'fixture', 'audio/webm') == 'Controleer de kaart'
    check(workplace, 'silentVoice')


def test_stop(workplace):
    check(workplace, 'stopTracks')


def test_intent(workplace):
    check(workplace, 'intent')


def test_provider(workplace):
    # Historical provider evidence, not a network call or on-device ASR benchmark.
    results = json.loads((Path(__file__).parent / 'fixtures/nox_provider_359.json').read_text())
    expected = [sha256(text.encode()).hexdigest() for text in (
        'markeer de tweede zin', 'neem de vorige zin mee', 'selecteer een kennisobject',
        'dat is geen uitzondering', 'waarom kan ik niet opslaan', 'selecteer het volgende kennisobject')]
    assert set(results) == {'nova', 'onyx'}
    assert len({t['input_sha256'] for s in results.values() for t in s['turns']}) == 12
    for sample in results.values():
        assert sample['live_silence_ms'] >= 2990
        assert 0 < sample['nonzero_chunks'] <= sample['audio_chunks']
        turns = sample['turns']
        assert len(turns) == len(expected)
        for route in ('live', 'stt'):
            assert all(t[route + '_ms'] > 0 for t in turns)
            assert turns[4][route + '_sha256'] == expected[4]
        assert len(turns[4]['delegations']) == 1
    for route in ('live', 'stt'):
        errors = sum(t[route + '_sha256'] != target for sample in results.values()
                     for t, target in zip(sample['turns'], expected, strict=True))
        assert errors == 2
    # The false delegation on the negation is material evidence, not permission to act.
    assert sum(len(s['turns'][3]['delegations']) for s in results.values()) == 1
    assert sum(s['live_seconds'] for s in results.values()) * .05 / 60 == pytest.approx(.0375)
    assert sum(3*s['stt_input'] + 5*s['stt_output'] for s in results.values()) == 1059  # micro-USD
    check(workplace, 'nextTurn')


def test_help_only_on_request(workplace):
    check(workplace, 'helpOnly')


def test_spoken_selection(workplace, tmp_path):
    check(workplace, 'spokenRange')
    for env in browser_server(tmp_path, 'tests.browser_nox_commands_fixture:app'):
        check(env, 'spokenObject')
