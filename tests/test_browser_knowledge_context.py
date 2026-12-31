"""Actual Chromium checks for full prose, exact second review and path alternatives.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs

Set METIS_BROWSER_EXECUTABLE to Chrome headless shell and
METIS_PLAYWRIGHT_MODULE to the installed Node Playwright module to run this test.
No browser runtime or dependency is introduced into the product.
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import time
import urllib.request

import pytest


@pytest.mark.browser(requires="executable")
@pytest.mark.parametrize('fixture,script', [
    ('tests.browser_knowledge_context_fixture', 'browser_knowledge_context_check.cjs'),
    ('tests.browser_source_context_fixture', 'browser_source_context_check.cjs'),
    ('tests.browser_source_exclusions_fixture', 'browser_source_exclusions_check.cjs'),
    ('tests.browser_heading_workplace_fixture', 'browser_heading_workplace_check.cjs'),
    ('tests.browser_continuation_workplace_fixture', 'browser_continuation_workplace_check.cjs'),
    ('tests.browser_formation_repair_fixture', 'browser_formation_repair_check.cjs'),
    ('tests.browser_graph_workplace_fixture', 'browser_graph_workplace_check.cjs'),
    ('tests.browser_source_recovery_fixture', 'browser_source_recovery_check.cjs'),
    ('tests.browser_personal_review_fixture', 'browser_personal_review_check.cjs'),
    ('tests.browser_content_review_fixture', 'browser_content_review_check.cjs'),
    ('tests.browser_insight_owner_fixture', 'browser_insight_owner_check.cjs'),
    ('tests.browser_insight_owner_fixture', 'browser_quality_refresh_check.cjs'),
    ('tests.browser_review_disposition_fixture', 'browser_review_disposition_check.cjs'),
    ('tests.browser_human_annotation_fixture', 'browser_guided_annotation_check.cjs'),
    ('tests.browser_annotation_suggestions_fixture', 'browser_annotation_suggestions_check.cjs'),
    ('tests.browser_annotation_suggestions_fixture', 'browser_card_actions_check.cjs'),
    ('tests.browser_annotation_suggestions_fixture', 'browser_card_discard_check.cjs'),
    ('tests.browser_old_format_annotation_fixture', 'browser_card_old_format_check.cjs'),
    ('tests.browser_annotation_suggestions_fixture', 'browser_card_application_check.cjs'),
    ('tests.browser_annotation_suggestions_fixture', 'browser_source_first_card_check.cjs'),
    ('tests.browser_saved_annotations_fixture', 'browser_saved_annotations_check.cjs'),
    ('tests.browser_human_annotation_fixture', 'browser_annotation_source_selection_check.cjs'),
    ('tests.browser_annotation_reading_fixture', 'browser_annotation_reading_check.cjs'),
    ('tests.browser_annotation_contents_fixture', 'browser_annotation_contents_check.cjs'),
    ('tests.browser_human_annotation_fixture', 'browser_annotation_binding_check.cjs'),
    ('tests.browser_human_annotation_fixture', 'browser_annotation_script_cache.cjs'),
    ('tests.browser_annotation_document_check_fixture', 'browser_annotation_document_check.cjs'),
    ('tests.browser_annotation_strength_label_fixture', 'browser_annotation_strength_label_check.cjs'),
    ('tests.browser_annotation_source_progress_fixture', 'browser_annotation_source_progress_check.cjs'),
    ('tests.browser_test_document_deletion_fixture', 'browser_test_document_deletion_check.cjs'),
    ('tests.browser_human_build_fixture', 'browser_human_build_check.cjs'),
    ('tests.browser_human_build_recovery_fixture', 'browser_human_build_recovery_check.cjs'),
    ('tests.browser_human_review_fixture', 'browser_human_review_check.cjs'),
    ('tests.browser_my_work_publication_fixture', 'browser_my_work_publication_check.cjs'),
])
def test_desktop_mobile_review_context_exact_revision_and_separate_paths(tmp_path, fixture, script):
    root = Path(__file__).resolve().parents[1]
    with socket.socket() as port:
        port.bind(('127.0.0.1', 0))
        address = port.getsockname()[1]
    base = f'http://127.0.0.1:{address}'
    env = dict(os.environ, PYTHONPATH=str(root), METIS_BROWSER_BASE=base,
               METIS_BROWSER_OUTPUT=str(tmp_path))
    import sys
    with (tmp_path/'server.log').open('w') as log:
        server = subprocess.Popen([sys.executable, '-m', 'uvicorn', fixture + ':app',
                                   '--host', '127.0.0.1', '--port', str(address)], cwd=root, env=env,
                                  stdout=log, stderr=log)
        try:
            # The personal board seeds a real second page of completed documents.
            startup_attempts = 600 if fixture == 'tests.browser_personal_review_fixture' else 200
            for _ in range(startup_attempts):
                try:
                    with urllib.request.urlopen(base+'/browser-manifest') as response:
                        json.load(response)
                    break
                except OSError:
                    time.sleep(.1)
            else:
                pytest.fail((tmp_path/'server.log').read_text())
            def run_browser_check(filename, *arguments):
                subprocess.run([env.get('METIS_BROWSER_NODE', 'node'), str(root/'tests'/filename), *arguments],
                               env=env, cwd=root, check=True, timeout=90)

            run_browser_check(script)
            if script == 'browser_human_review_check.cjs':
                # Recovery must reach Review with a newly built version of the same object.
                result = json.loads((tmp_path / 'human-review-result.json').read_text())
                assert result['current'] and result['current'] != result['previous']
            expected_screenshots = {'browser_guideline_selection_check.cjs':5,
                                    'browser_guided_annotation_check.cjs':9,
                                    'browser_quality_refresh_check.cjs':4,'browser_annotation_suggestions_check.cjs':7,
                                    'browser_personal_review_check.cjs':16,
                                    'browser_saved_annotations_check.cjs':5,
                                    'browser_heading_workplace_check.cjs':2,
                                    'browser_continuation_workplace_check.cjs':2,
                                    'browser_source_context_check.cjs':2,
                                    'browser_source_exclusions_check.cjs':2,
                                    'browser_formation_repair_check.cjs':2,
                                    'browser_review_disposition_check.cjs':4,
                                    'browser_graph_workplace_check.cjs':8,
                                    'browser_source_first_card_check.cjs':9,
                                    'browser_card_actions_check.cjs':4,
                                    'browser_card_discard_check.cjs':4,
                                    'browser_card_old_format_check.cjs':2,
                                    'browser_card_application_check.cjs':2,
                                    'browser_annotation_source_selection_check.cjs':7,
                                    'browser_annotation_reading_check.cjs':3,
                                    'browser_annotation_contents_check.cjs':4,
                                    'browser_annotation_binding_check.cjs':2,
                                    'browser_annotation_script_cache.cjs':2,
                                    'browser_annotation_document_check.cjs':2,
                                    'browser_annotation_strength_label_check.cjs':2,
                                    'browser_annotation_source_progress_check.cjs':4,
                                    'browser_test_document_deletion_check.cjs':5,
                                    'browser_human_build_check.cjs':14,
                                    'browser_human_build_recovery_check.cjs':2,
                                    'browser_human_review_check.cjs':11,
                                    'browser_my_work_publication_check.cjs':2}.get(script,6)
            assert len(list(tmp_path.glob('*.png'))) == expected_screenshots
            if script == 'browser_card_discard_check.cjs':
                # Each route gets a fresh browser, source and output on the same live fixture.
                for folder, check, prefix, steps in [
                    ('findings', 'browser_finding_check.cjs', 'finding', ('question', 'selection', 'score')),
                    ('sharing', 'browser_annotation_sharing_check.cjs', 'sharing', ('saved', 'replace', 'unlink')),
                ]:
                    output = tmp_path / folder
                    output.mkdir()
                    env['METIS_BROWSER_OUTPUT'] = str(output)
                    for width in (1440, 390):
                        run_browser_check(check, str(width))
                    assert {p.name for p in output.glob('*.png')} == {
                        f'{prefix}-{width}-{step}.png' for width in (1440, 390) for step in steps}
            if script == 'browser_card_actions_check.cjs':
                # Separate browser, document and output on the same live fixture.
                output = tmp_path / 'fields'
                output.mkdir()
                env['METIS_BROWSER_OUTPUT'] = str(output)
                for width in (1440, 390):
                    run_browser_check('browser_field_search_check.cjs', str(width))
                assert {p.name for p in output.glob('*.png')} == {
                    f'fields-{width}-{step}.png' for width in (1440, 390)
                    for step in ('independent', 'menu', 'reopened', 'finding')}
            if script == 'browser_card_application_check.cjs':
                # Exercise both card-level and shared proposals against the same
                # running application, each in a fresh browser with its own source.
                run_browser_check('browser_annotation_document_context_check.cjs')
                assert {p.name for p in tmp_path.glob('document-*.png')} == {
                    'document-independent.png', 'document-mobile.png', 'document-card.png'}
                for prefix, check in [('recommendation', 'browser_recommendation_check.cjs'),
                                      ('definition', 'browser_definition_check.cjs')]:
                    for width in (1440, 390):
                        run_browser_check(check, str(width))
                    assert {p.name for p in tmp_path.glob(f'{prefix}-*.png')} == {
                        f'{prefix}-{width}-{step}.png' for width in (1440, 390)
                        for step in ('question', 'selection', 'reopened')}
        finally:
            server.terminate()
            server.wait(timeout=15)
