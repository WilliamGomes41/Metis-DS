"""No new empty rejection handlers on the draft and proposal-answer paths (#1567)."""
from pathlib import Path
import re

import pytest


EDITOR = Path(__file__).resolve().parents[1] / 'src/vorming/human_annotation_editor.js'
HANDLER_START = re.compile(
    r'(?:\bcatch(?:\s*\([^()]*\))?|'
    r'\.catch\s*\(\s*(?:async\s*)?(?:function\s*\([^()]*\)|(?:\([^()]*\)|\w+)\s*=>))'
    r'\s*\{',
)


def empty_body(editor, pos, end):
    """Consume each comment once, stopping at its first terminator."""
    while pos < end:
        if editor[pos].isspace() or editor[pos] == ';':
            pos += 1
        elif editor.startswith('/*', pos):
            close = editor.find('*/', pos + 2, end)
            if close == -1:
                return False
            pos = close + 2
        elif editor.startswith('//', pos):
            pos += 2
            while pos < end and editor[pos] not in '\r\n\u2028\u2029':
                pos += 1
        else:
            return editor[pos] == '}'
    return False


def empty_handlers(editor):
    for start, end in [('function sendApplicationAnswers(', 'function finishDiscard('),
                       ('function change(', 'async function finishCurrent(')]:
        lower = editor.index(start)
        upper = editor.index(end, lower)
        for match in HANDLER_START.finditer(editor, lower, upper):
            if empty_body(editor, match.end(), upper):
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


def test_handler_guard_stops_at_first_comment_end():
    source = EDITOR.read_text()
    example = 'flush().catch(() => { /* first */ warn(); /* last */ });'
    editor = source.replace('function change() {', 'function change() {\n' + example)
    assert not list(empty_handlers(editor))


@pytest.mark.parametrize('comments', ['/**/' * 2048, '//' * 2048 + '\n'])
def test_handler_guard_handles_repeated_comment_markers(comments):
    source = EDITOR.read_text()
    for action, expected in [(';', 1), ('warn();', 0)]:
        example = 'flush().catch(() => {' + comments + action + '});'
        editor = source.replace('function sendApplicationAnswers() {',
                                'function sendApplicationAnswers() {\n' + example)
        assert len(list(empty_handlers(editor))) == expected
