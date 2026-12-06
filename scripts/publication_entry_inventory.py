#!/usr/bin/env python3
"""Inventory the old #1293 entry points and their callers; read-only.

#1293 moves publication to Publiceren per knowledge object and retires the
stand-alone Documentdiagnose page. Its slice 7 requires a caller inventory
before and after each switch. This script produces that inventory with the
same command for the baseline (a git ref) and the treatment (the work tree):

    python scripts/publication_entry_inventory.py --ref origin/main --output output/inventory-baseline.json
    python scripts/publication_entry_inventory.py --output output/inventory-treatment.json
    python scripts/publication_entry_inventory.py --compare output/inventory-baseline.json output/inventory-treatment.json

``--retired NAME`` fails when an entry still has callers in ``src/``; use it
only after the slice that retires that entry. ``--limit NAME=N`` fails when an
entry has more than N callers in ``src/``, for a deliberately kept compatibility
caller. ``--kept NAME`` fails when a supported evidence route has disappeared. The script never runs Metis code.

# release-control-evidence: scope/belofte
# release-control-evidence: releasebewijs
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# name -> (description, regex). The regexes match source text, not runtime routes.
ENTRIES: dict[str, tuple[str, str]] = {
    'diagnosis_html': (
        'Documentdiagnose HTML: GET /inzicht/document and links to it (subpaths excluded)',
        r'/inzicht/document(?![/\w-])',
    ),
    'diagnosis_label': (
        'Visible "Documentdiagnose" label or call to action',
        r'Documentdiagnose',
    ),
    'evidence_routes': (
        'Supported evidence downloads under /inzicht/document/<export>',
        r'/inzicht/document/(verwerkingsspoor|publicatiebewijs|blokkade|passages|verwerkingsbewijs|diagnostiek|detaildiagnostiek)\b',
    ),
    'document_publish': (
        'Document-level publish command POST /publish',
        r'''(method=\\?["']post\\?["'][^>]*action=\\?["']/publish\\?["']|@app\.post\(\s*["']/publish["'])''',
    ),
    'document_withdraw': (
        'Document-level withdraw command POST /publish/withdraw',
        r'/publish/withdraw\b',
    ),
}
SCOPES = ('src', 'tests')


def _git_grep(pattern: str, ref: str | None, scope: str) -> list[str]:
    command = ['git', '-C', str(ROOT), 'grep', '-n', '-P', '-e', pattern]
    if ref:
        command.append(ref)
    command += ['--', scope]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode not in (0, 1):
        raise SystemExit(f'git grep failed for {scope}: {result.stderr.strip()}')
    lines = result.stdout.splitlines()
    if ref:
        lines = [line.split(':', 1)[1] for line in lines]  # drop "<ref>:"
    return sorted(line.split(':', 2)[0] + ':' + line.split(':', 2)[1] for line in lines)


def _revision(ref: str | None) -> str:
    command = ['git', '-C', str(ROOT), 'rev-parse', ref or 'HEAD']
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()


def inventory(ref: str | None = None) -> dict:
    entries = {}
    for name, (description, pattern) in ENTRIES.items():
        found = {scope: _git_grep(pattern, ref, scope) for scope in SCOPES}
        entries[name] = {
            'description': description,
            'pattern': pattern,
            'counts': {scope: len(found[scope]) for scope in SCOPES},
            'callers': found,
        }
    return {
        'source': ref or 'worktree',
        'revision': _revision(ref),
        'dirty_worktree': ref is None and bool(subprocess.run(
            ['git', '-C', str(ROOT), 'status', '--porcelain', '--', *SCOPES],
            capture_output=True, text=True, check=True).stdout.strip()),
        'entries': entries,
    }


def compare(baseline: dict, treatment: dict) -> dict:
    diff = {}
    for name in ENTRIES:
        before = baseline['entries'][name]
        after = treatment['entries'][name]
        diff[name] = {
            scope: {
                'baseline': before['counts'][scope],
                'treatment': after['counts'][scope],
                'delta': after['counts'][scope] - before['counts'][scope],
                'removed': sorted(set(before['callers'][scope]) - set(after['callers'][scope])),
                'added': sorted(set(after['callers'][scope]) - set(before['callers'][scope])),
            }
            for scope in SCOPES
        }
    return {'baseline': baseline['revision'], 'treatment': treatment['revision'], 'entries': diff}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n', 1)[0])
    parser.add_argument('--ref', help='git ref to inventory instead of the work tree')
    parser.add_argument('--output', type=Path, help='write the inventory JSON here')
    parser.add_argument('--compare', nargs=2, type=Path, metavar=('BASELINE', 'TREATMENT'))
    parser.add_argument('--retired', action='append', default=[], choices=sorted(ENTRIES),
                        help='require zero callers in src/ for this entry')
    parser.add_argument('--limit', action='append', default=[], metavar='NAME=N',
                        help='require at most N callers in src/ for this entry')
    parser.add_argument('--kept', action='append', default=[], choices=sorted(ENTRIES),
                        help='require at least one caller in src/ for this entry')
    args = parser.parse_args(argv)
    limits = {}
    for item in args.limit:
        name, _, maximum = item.partition('=')
        if name not in ENTRIES or not maximum.isdigit():
            parser.error(f'--limit expects NAME=N with NAME in {sorted(ENTRIES)}: {item}')
        limits[name] = int(maximum)

    if args.compare:
        baseline, treatment = (json.loads(path.read_text(encoding='utf-8')) for path in args.compare)
        result = compare(baseline, treatment)
        current = treatment
    else:
        result = current = inventory(args.ref)
    text = json.dumps(result, indent=2, ensure_ascii=False) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding='utf-8')
    else:
        sys.stdout.write(text)

    failures = [f'{name}: {current["entries"][name]["counts"]["src"]} caller(s) remain in src/'
                for name in args.retired if current['entries'][name]['counts']['src']]
    failures += [f'{name}: {current["entries"][name]["counts"]["src"]} caller(s) in src/, limit {maximum}'
                 for name, maximum in limits.items() if current['entries'][name]['counts']['src'] > maximum]
    failures += [f'{name}: no caller left in src/' for name in args.kept
                 if not current['entries'][name]['counts']['src']]
    for failure in failures:
        print(f'FAIL {failure}', file=sys.stderr)
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
