#!/usr/bin/env python3
"""Compare both isolation strategies on the same committed console test portion.

The rollback experiment lives only in a detached worktree. It borrows the
existing workflow transaction boundary, leaving independent readers/canonical
commits intact so correctness failures cannot be hidden by the benchmark.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.benchmarks.console_fixture import PORTION, measure


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--ref', default='HEAD')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    ref = subprocess.check_output(['git', 'rev-parse', args.ref], cwd=ROOT, text=True).strip()
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    results = measure(ref, output)
    report = {'commit': ref, 'portion': PORTION, 'postgres_dsn_redacted': True,
              'strategies': results, 'selected': 'template',
              'decision': 'Rollback is eligible only when every existing case passes with independent readers and commits.'}
    output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    return 0 if template_accepted(results['template']) else 1


def template_accepted(result):
    """Benchmark evidence only for a clean pytest run of the whole selected portion."""
    return (result['exit_code'] == 0 and result['tests'] > 0
            and not result['failures'] and not result['skipped'])


if __name__ == '__main__':
    raise SystemExit(main())
