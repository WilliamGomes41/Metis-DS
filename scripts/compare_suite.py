"""Compare complete CI reports for the exact PR base and tested merge commit."""
import argparse
import ast
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET

from scripts.ci_test_shards import collection_digest


@dataclass
class Suite:
    runtime: tuple
    status: dict
    excluded: set


def read_suite(path, commit, *, count=10):
    data = json.loads(path.read_text())
    groups = data['shards']
    digest = data['collection_digest']
    if (data['commit'] != commit or data['exit_code'] or data['failures']
            or data['errors'] or data['postgres_skips']
            or sorted(s['shard_index'] for s in groups) != list(range(count))):
        raise ValueError(f'Invalid or incomplete CI report for {commit}')
    ids = []
    excluded = set()
    for group in groups:
        if (group['commit'] != commit or group['exit_code'] or group['shard_count'] != count
                or group['collection_digest'] != digest
                or sorted(group['selected']) != sorted(group['finished'])):
            raise ValueError('Unfinished or mismatched test group')
        ids.extend(group['selected'])
        excluded.update(group.get('excluded', []))
    if (not ids or len(ids) != len(set(ids)) or collection_digest(ids) != digest
            or len(ids) != data['collected'] or len(ids) != data['tests']):
        raise ValueError('Incomplete test collection')
    status = {}
    cases = ET.parse(path.with_suffix('.xml')).iter('testcase')
    for node, case in zip(ids, cases, strict=True):
        # Parameters can contain :: (for example IPv6 addresses).
        parts = node.partition('[')[0].split('::')
        module = parts[0].removesuffix('.py').replace('/', '.')
        if (case.get('classname') != '.'.join([module, *parts[1:-1]])
                or case.get('name') != node.split('::', len(parts)-1)[-1]
                or case.find('failure') is not None or case.find('error') is not None):
            raise ValueError(f'JUnit mismatch: {node}')
        status[node] = 'skipped' if case.find('skipped') is not None else 'passed'
    if list(status.values()).count('skipped') != data['skipped']:
        raise ValueError('Inconsistent skip count')
    return Suite((data['python'], data['postgres_version']), status, excluded)


def compare(before, after, excluded, renames):
    removed = before.keys() - after.keys()
    added = after.keys() - before.keys()
    if (not renames.keys() <= removed or not set(renames.values()) <= added
            or len(set(renames.values())) != len(renames)):
        raise ValueError('Test replacements must be one-to-one, old ID to new ID')
    missing = removed - renames.keys()
    previous = {renames.get(k, k): v for k, v in before.items()}
    return dict(missing=sorted(missing - excluded), excluded=sorted(missing & excluded),
                new_skips=sorted(k for k in after if after[k] == 'skipped'
                                 and previous.get(k) != 'skipped'))


def git(*args):
    return subprocess.check_output(['git', *args], text=True)


def normalized_test(module, name):
    tree = ast.parse(module)
    matches = [f for f in tree.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
               and f.name == name]
    if len(matches) != 1:
        raise ValueError('Expected one top-level test function')
    matches[0].name = 'test_normalized'
    return ast.dump(tree)


def verified_renames(base, head):
    # A claim alone cannot exempt a test. Accept only an otherwise unchanged
    # module or a byte-identical file move, with an explicit old -> new ID.
    messages = git('log', '--no-merges', '--format=%B', f'{base}..{head}')
    mapping = {}
    for line in messages.splitlines():
        if not line.startswith('Test-rename: '):
            continue
        old, new = line.removeprefix('Test-rename: ').split(' -> ')
        if old in mapping:
            raise ValueError('Duplicate replacement')
        left, right = old.split('::', 1), new.split('::', 1)
        for path, _ in (left, right):
            if not re.fullmatch(r'tests/(?:[\w-]+/)*[\w-]+\.py', path):
                raise ValueError('Expected a test module')
        a, b = git('show', f'{base}:{left[0]}'), git('show', f'{head}:{right[0]}')
        if left[1] == right[1] and a == b:
            mapping[old] = new
            continue
        if (left[0] != right[0] or left[1].partition('[')[2] != right[1].partition('[')[2]
                or normalized_test(a, left[1].partition('[')[0])
                != normalized_test(b, right[1].partition('[')[0])):
            raise ValueError(f'Unproven replacement: {old} -> {new}')
        mapping[old] = new
    return mapping


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate Test-retire field')
    return result


def _functions(tree):
    for item in tree.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield item.name, item
        elif isinstance(item, ast.ClassDef):
            for method in item.body:
                if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    yield f'{item.name}.{method.name}', method


def _signature(node):
    node.name = '_'
    return ast.dump(node)


def _bindings(node, scope=''):
    # Branches retain their enclosing scope. Function locals cannot bind methods.
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        yield scope + node.name
        return
    if isinstance(node, ast.ClassDef):
        yield scope + node.name
        scope += node.name + '.'
    elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
        yield scope + node.id
    elif isinstance(node, ast.alias):
        yield scope + (node.asname or node.name.split('.')[0])
    for child in ast.iter_child_nodes(node):
        yield from _bindings(child, scope)


def _removals(base, head):
    # Only direct definitions can justify a claim. Look for retained names
    # and identical code at every depth, including conditional definitions.
    paths = git('diff', '--no-renames', '--name-only', '-z', base, head, '--', 'src').split('\0')
    before, bindings, retained = {}, set(), set()
    for revision in (base, head):
        files = set(git('ls-tree', '-r', '-z', '--name-only', revision, '--', 'src').split('\0'))
        for path in paths:
            if not path.endswith('.py') or path not in files:
                continue
            tree = ast.parse(git('show', f'{revision}:{path}'))
            if revision == base:
                for name, node in _functions(tree):
                    before[path, name] = _signature(node)
                continue
            # Match surviving direct definitions once by path and qualified name.
            # An additional copy elsewhere still counts as a move.
            direct = {node: name for name, node in _functions(tree)}
            matched = set()
            bindings.update((path, name) for name in _bindings(tree))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    name = direct.get(node)
                    signature = _signature(node)
                    if name not in matched and before.get((path, name)) == signature:
                        matched.add(name)
                    else:
                        retained.add(signature)
                elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
                    if isinstance(node.value, ast.Name):
                        bindings.add((path, f'{node.value.id}.{node.attr}'))
                    elif isinstance(node.value, ast.Attribute):
                        bindings.add((path, f'{node.value.attr}.{node.attr}'))
    return {f'{path}::{name}' for (path, name), body in before.items()
            if (path, name) not in bindings and body not in retained}


def _retirements(base, head):
    changes = git('diff', '--no-renames', '--name-status', '-z', base, head,
                  '--', 'config/test-retire').split('\0')[:-1]
    if not changes:
        return []
    if len(changes) != 2 or changes[0] != 'A' or not re.fullmatch(
            r'config/test-retire/MET-[1-9][0-9]*\.json', changes[1]):
        raise ValueError('Expected one new immutable Test-retire file')
    rows = json.loads(git('show', f'{head}:{changes[1]}'), object_pairs_hook=_unique)
    if not isinstance(rows, list) or not rows:
        raise ValueError('Empty Test-retire evidence')
    removed = _removals(base, head)
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {'test', 'guard', 'removed', 'reason'}
                or not all(isinstance(v, str) and v.strip() for v in row.values())
                or not re.fullmatch(r'tests/(?:[\w-]+/)*test_[\w-]+\.py::.+', row['guard'])
                or row['removed'] not in removed):
            raise ValueError(f'Invalid Test-retire evidence or retained function: {row}')
    return rows


def assess(base, head, before, after, excluded, *, local=False):
    """One decision for CI evidence and the local pytest collection."""
    renames = verified_renames(base, head)
    losses = compare(before, after, excluded, renames)
    missing = set(losses['missing'])
    rows = _retirements(base, head)
    guards = {}
    for row in rows:
        old, guard = row['test'], row['guard']
        if (old not in missing or guard in excluded or guard in renames.values()
                or after.get(guard) != ('collected' if local else 'passed')):
            raise ValueError(f'Unproven Test-retire: {old} -> {guard}')
        missing.remove(old)
        guards[old] = guard
    if local and guards:
        from scripts.agent_proof import verify_mapped
        verify_mapped(guards)
    losses['missing'] = sorted(missing)
    return losses, rows, renames


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base')
    parser.add_argument('previous', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    head = git('rev-parse', 'HEAD').strip()
    before = read_suite(args.previous, args.base)
    after = read_suite(args.candidate, head)
    if before.runtime != after.runtime:
        raise ValueError(f'Runtime mismatch: {before.runtime} vs {after.runtime}')
    losses, retired, mapping = assess(args.base, head, before.status, after.status, after.excluded)
    print(json.dumps(dict(base=args.base, candidate=head, renames=mapping, retired=retired, **losses), indent=2))
    return int(any(losses.values()))


if __name__ == '__main__':
    raise SystemExit(main())
