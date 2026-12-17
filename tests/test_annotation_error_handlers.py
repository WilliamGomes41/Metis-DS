"""No new empty rejection handlers on the draft and proposal-answer paths (#1567)."""
from pathlib import Path
import re

import pytest


EDITOR = Path(__file__).resolve().parents[1] / 'src/vorming/human_annotation_editor.js'
EMPTY_HANDLER = re.compile(
    r'(?:\bcatch\s*(?:\([^()]*\))?|'
    r'\.catch\s*\(\s*(?:async\s*)?(?:function\s*\([^()]*\)|(?:\([^()]*\)|\w+)\s*=>))'
    r'\s*\{(?:\s|;|/\*.*?\*/|//[^\n]*)*\}', re.DOTALL,
)


def empty_handlers(editor):
    for start, end in [('function sendApplicationAnswers(', 'function finishDiscard('),
                       ('function change(', 'async function finishCurrent(')]:
        lower = editor.index(start)
        upper = editor.index(end, lower)
        for match in EMPTY_HANDLER.finditer(editor, lower, upper):
            yield editor.count('\n', 0, match.start()) + 1


def test_annotation_draft_and_answer_handlers_are_not_empty():
    assert not list(empty_handlers(EDITOR.read_text()))


@pytest.mark.parametrize('example', [
    'flush().catch(() => {});',
    'flush().catch(error => { /* ignored */ });',
    'try { await flush(); } catch (e) {\n // ignored\n }',
])
def test_draft_handler_guard_detects_a_silent_failure(example):
    editor = EDITOR.read_text().replace('function change() {', 'function change() {\n' + example)
    assert len(list(empty_handlers(editor))) == 1
