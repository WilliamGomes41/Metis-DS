#!/usr/bin/env python3
"""Partition the complete pytest collection and require complete executed proof."""
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


def collection_digest(nodes):
    return hashlib.sha256(json.dumps(sorted(nodes), separators=(',', ':')).encode()).hexdigest()


def distribute(files, timings, count):
    if count < 1:
        raise ValueError('shard count must be positive')
    loads = [0.0] * count
    plan = {}
    # Longest files first; the timing file is a hint, never an allowlist.
    for path in sorted(set(files), key=lambda p: (-max(float(timings.get(p, 1)), .01), p)):
        index = min(range(count), key=lambda i: (loads[i], i))
        plan[path] = index
        loads[index] += max(float(timings.get(path, 1)), .01)
    return plan


def pytest_addoption(parser):
    parser.addoption('--metis-shard-index', type=int, default=None)
    parser.addoption('--metis-shard-count', type=int, default=None)
    parser.addoption('--metis-shard-manifest', type=Path, default=None)


def pytest_configure(config):
    index, count = config.getoption('--metis-shard-index'), config.getoption('--metis-shard-count')
    if index is None or count is None or not 0 <= index < count:
        raise ValueError('require 0 <= shard index < shard count')
    config._metis_shard_finished = []
    config._metis_excluded = set()


def pytest_collection_finish(session):
    # Partition only after pytest has applied user filters.
    config, items = session.config, session.items
    index, count = config.getoption('--metis-shard-index'), config.getoption('--metis-shard-count')
    timings = json.loads((ROOT/'config/test-suite-timings.json').read_text())['file_seconds']
    nodes = [item.nodeid for item in items]
    if len(nodes) != len(set(nodes)):
        raise ValueError('duplicate test IDs in full collection')
    files = [item.nodeid.split('::', 1)[0] for item in items]
    plan = distribute(files, timings, count)
    selected, deselected = [], []
    for item, path in zip(items, files):
        (selected if plan[path] == index else deselected).append(item)
    items[:] = selected
    config._metis_distributing = True
    try:
        config.hook.pytest_deselected(items=deselected)
    finally:
        config._metis_distributing = False
    config._metis_shard_selection = dict(shard_index=index, shard_count=count,
        collection_digest=collection_digest(nodes), collected=len(nodes),
        selected=[item.nodeid for item in selected],
        browser_nodes=[item.nodeid for item in selected if item.get_closest_marker("browser")])


class ExecutionRecorder:
    def __init__(self, config):
        self.config = config

    def pytest_deselected(self, items):
        # Exclude only real filters. Other shards own the partitioned cases.
        if not getattr(self.config, '_metis_distributing', False):
            self.config._metis_excluded.update(item.nodeid for item in items)

    def pytest_runtest_logfinish(self, nodeid, location):
        self.config._metis_shard_finished.append(nodeid)


def pytest_sessionstart(session):
    # Keep merge usable without pytest. Shards record proof but allow ordinary
    # skips and deselections, so omit the local move check's sessionfinish.
    from scripts import pytest_move_proof

    class ShardProof:
        pytest_itemcollected = staticmethod(pytest_move_proof.pytest_itemcollected)
        pytest_runtest_call = staticmethod(pytest_move_proof.pytest_runtest_call)
        pytest_runtest_makereport = staticmethod(pytest_move_proof.pytest_runtest_makereport)

    session.config.pluginmanager.register(ShardProof())
    session.config.pluginmanager.register(ExecutionRecorder(session.config))


def pytest_sessionfinish(session, exitstatus):
    from scripts import pytest_move_proof
    config = session.config
    selection = getattr(config, '_metis_shard_selection', {})
    # A test can set arbitrary JUnit properties. Require confirmation from
    # the call hook as well, including successful setup and teardown.
    selection['strict_xfails'] = [
        item.nodeid for item in session.items
        if item not in pytest_move_proof._pending
        and ('metis_move_proof', f'strict_xfail/{session.testscollected}') in item.user_properties
    ]
    if not config.option.collectonly and not exitstatus:
        required = set(selection["browser_nodes"])
        passed = {item.nodeid for item in session.items
                  if item not in pytest_move_proof._pending
                  and ("metis_move_proof", f"passed/{session.testscollected}") in item.user_properties}
        missing = required - passed.intersection(config._metis_shard_finished)
        if missing:
            print("Missing successful browser execution:", sorted(missing))
            session.exitstatus = exitstatus = 1
    selection.update(excluded=sorted(config._metis_excluded),
                     finished=config._metis_shard_finished, pytest_exit_code=int(exitstatus))
    path = config.getoption('--metis-shard-manifest')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(selection, indent=2)+'\n')


def browser_cases(manifest, junit):
    """Match every collected browser-job ID to one completed, passing JUnit case."""
    from scripts.agent_proof import junit_identity

    report = json.loads(Path(manifest).read_text())
    selected = report["selected"]
    root = ET.parse(junit)
    cases = [(c.attrib["classname"], c.attrib["name"]) for c in root.iter("testcase")]
    if (not selected or report["pytest_exit_code"] or selected != report["finished"]
            or len(set(selected)) != len(selected)
            or sorted(cases) != sorted(map(junit_identity, selected))
            or any(next(root.iter(tag), None) is not None for tag in ("skipped", "failure", "error"))):
        raise ValueError("Missing or unsuccessful browser proof")
    return cases


def merge(directory, output, *, count, python_version, commit, baseline=None):
    reports = [json.loads(path.read_text()) for path in sorted(Path(directory).rglob('result.json'))]
    if len(reports) != count or {r['shard_index'] for r in reports} != set(range(count)):
        raise ValueError('missing or duplicate shard')
    all_nodes = []
    suites = ET.Element('testsuites')
    reference = reports[0]
    for report in reports:
        if (report['commit'] != commit or '.'.join(report['python'].split('.')[:2]) != python_version
                or report['shard_count'] != count
                or report['collection_digest'] != reference['collection_digest']
                or report['collected'] != reference['collected']
                or report.get('postgres_version', 0) // 10000 != 16):
            raise ValueError('shards disagree on commit, Python, collection or PostgreSQL 16')
        if report['exit_code'] or report.get('postgres_skips') or report.get('junit_missing'):
            raise ValueError('failed or skipped PostgreSQL execution')
        if (len(report['selected']) != len(set(report['selected']))
                or sorted(report['selected']) != sorted(report['finished'])):
            raise ValueError('incomplete test execution')
        all_nodes.extend(report['selected'])
    if (len(all_nodes) != len(set(all_nodes)) or len(all_nodes) != reference['collected']
            or collection_digest(all_nodes) != reference['collection_digest']):
        raise ValueError('shards are not an exact partition of the complete collection')
    for path in sorted(Path(directory).rglob('result.json')):
        root = ET.parse(path.with_suffix('.xml')).getroot()
        if list(root.iter('failure')) or list(root.iter('error')):
            raise ValueError('JUnit contains failures despite successful shard report')
        suites.extend(deepcopy(list(root)) if root.tag == 'testsuites' else [deepcopy(root)])
    cases = list(suites.iter('testcase'))
    if not cases:
        raise ValueError('no executed JUnit evidence')
    report = dict(commit=commit, python=reference['python'],
        seconds=round(sum(r['seconds'] for r in reports), 3),
        wall_seconds=max(r['seconds'] for r in reports), exit_code=0,
        tests=len(cases), failures=0, errors=0,
        skipped=len(list(suites.iter('skipped'))), postgres_skips=[],
        postgres_version=reference['postgres_version'], collected=len(all_nodes),
        collection_digest=reference['collection_digest'], shards=reports)
    if baseline:
        before = json.loads(Path(baseline).read_text())
        report.update(baseline_seconds=before['seconds'],
            ratio=report['seconds']/before['seconds'],
            within_twice_baseline=report['seconds'] <= 2*before['seconds'])
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(suites).write(output.with_suffix('.xml'), encoding='utf-8', xml_declaration=True)
    output.write_text(json.dumps(report, indent=2)+'\n')
    if report.get('within_twice_baseline') is False:
        raise ValueError('summed suite cost exceeds twice baseline')
    return report


def browser_overlap(report, commit, browser_commit, cases, counts, *, count=10):
    """Compare the two validated browser groups with this run's merged suite."""
    from scripts.agent_proof import junit_identity
    from scripts.compare_suite import read_suite

    if (browser_commit != commit or not commit or not isinstance(counts, list)
            or len(counts) != 2 or any(type(n) is not int or n <= 0 for n in counts)
            or not isinstance(cases, list) or len(cases) != sum(counts)
            or any(not isinstance(row, list) or len(row) != 2
                   or not all(isinstance(s, str) and s for s in row) for row in cases)):
        raise ValueError('Incomplete or mismatched browser evidence')
    ids = list(map(tuple, cases))
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate browser case')
    suite = read_suite(report, commit, count=count)
    statuses = {junit_identity(node): status for node, status in suite.status.items()}
    if len(statuses) != len(suite.status):
        raise ValueError('Ambiguous suite identity')

    lines = ['## Browserproeven die ook in de suite slaagden', '']
    for label, group in [('Chromium', ids[:counts[0]]), ('Aanvullend', ids[counts[0]:])]:
        missing = [key for key in group if statuses.get(key) != 'passed']
        lines.append(f'- {label}: {len(group) - len(missing)}/{len(group)}')
        if missing:
            lines.append('')
            for key in missing:
                name = '::'.join(key).replace('\r', ' ').replace('\n', ' ')
                lines.append(f'      {name} ({statuses.get(key, "ontbreekt")})')
            lines.append('')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('merge')
    command.add_argument('--directory', type=Path, required=True)
    command.add_argument('--output', type=Path, required=True)
    command.add_argument('--count', type=int, required=True)
    command.add_argument('--python-version', required=True)
    command.add_argument('--commit', required=True)
    command.add_argument('--baseline', type=Path)
    overlap = commands.add_parser('overlap')
    overlap.add_argument('report', type=Path)
    args = parser.parse_args()
    if args.command == 'overlap':
        try:
            summary = browser_overlap(
                args.report, os.environ['GITHUB_SHA'], os.environ['BROWSER_COMMIT'],
                json.loads(os.environ['BROWSER_CASES']), json.loads(os.environ['BROWSER_COUNTS']))
        except (ValueError, KeyError, TypeError, OSError, ET.ParseError):
            # This observation is separate from the mandatory suite and browser gates.
            summary = 'Browseroverlap niet vastgesteld. Het uitvoeringsbewijs ontbreekt of is ongeldig.'
            print(f'::warning::{summary}')
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as out:
            print(summary, file=out)
        return
    report = merge(args.directory, args.output, count=args.count, python_version=args.python_version,
                   commit=args.commit, baseline=args.baseline)
    print(json.dumps({k: v for k, v in report.items() if k != 'shards'}))


if __name__ == '__main__':
    main()
