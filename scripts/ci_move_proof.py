"""Verify the pre-push selection against existing PR test results (no pytest rerun)."""
import ast
from collections import Counter
import json
import os
from pathlib import Path
import sys
import time

from scripts import check_move_tests
from scripts.compare_suite import git, read_suite


def check_revision(base, head):
    parents = git('show', '-s', '--format=%P', 'HEAD').split()
    if parents != [base, head] or git('rev-parse', 'HEAD^{tree}') != git('rev-parse', head+'^{tree}'):
        raise ValueError('Expected the merge of the exact PR base and head with the head tree. Update branch.')


def bindings(source):
    """Include nested definitions and imports even when the local selector has no old name."""
    definitions, imports = Counter(), Counter()

    def visit(node, scope):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope += (node.name,)
            definitions[scope] += 1
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            imports[scope, ast.dump(node)] += 1
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(ast.parse(source), ())
    return definitions, imports


def selection(changes, tests):
    production = {p: pair for p, pair in changes.items() if p.startswith('src/')}
    moved = any(check_move_tests.affected(production))
    for before, after in changes.values():
        old, old_imports = bindings(before)
        new, new_imports = bindings(after)
        if old - new or old_imports != new_imports:
            moved = True
            break
    if not moved:
        return set()
    selected = check_move_tests.select(production, tests, changes)
    paths = {path for path in selected if Path(path).name.startswith('test_')}
    if not paths:
        raise ValueError('No test selected for Python move/import. Add a focused regression test.')
    return paths


def verify(paths, status, browser):
    executed = set()
    for node, result in status.items():
        path = node.partition('::')[0]
        if path not in paths:
            continue
        if result == 'skipped':
            parts = node.partition('[')[0].split('::')
            module = path.removesuffix('.py').replace('/', '.')
            classname = '.'.join([module, *parts[1:-1]])
            if [classname, node.split('::', len(parts)-1)[-1]] in browser:
                result = 'passed'
        if result != 'passed':
            raise ValueError(f'Incomplete move evidence for {node}: {result}')
        executed.add(path)
    if paths - executed:
        raise ValueError(f'Missing move evidence: {sorted(paths - executed)}')


def main(base, head, report):
    start = time.monotonic()
    check_revision(base, head)
    merge = git('rev-parse', 'HEAD').strip()
    print(f'Move proof base={base} head={head} tested={merge}')
    changed = git('diff', '--name-only', '--no-renames', '-z', base, head, '--', '*.py').split('\0')
    prior = set(git('ls-tree', '-r', '-z', '--name-only', base).split('\0'))
    changes = {p: (git('show', f'{base}:{p}') if p in prior else '',
                   Path(p).read_bytes() if Path(p).exists() else '') for p in changed if p}
    tests = {p: Path(p).read_bytes() for p in git('ls-files', '-z', 'tests/*.py').split('\0') if p} if changes else {}
    paths = selection(changes, tests)
    if paths:
        suite = read_suite(report, merge)
        verify(paths, suite.status, json.loads(os.environ['BROWSER_CASES']))
        print('Executed selection:', *sorted(paths))
    else:
        print('Outside Python move/import scope')
    print(f'Move proof elapsed {time.monotonic() - start:.3f}s')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
