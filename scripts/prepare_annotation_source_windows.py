#!/usr/bin/env python3
"""Check or populate the derived text windows of already prepared prose sources."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main():
    from src.operations_console_v1 import ConsoleError
    from src.vorming.annotation_source_window_v1 import prepare_existing_windows
    from src.workflows.workflow_documents_cutover_v1 import PostgresWorkflowDocumentRuntimeStore

    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true', help='Read-only readiness check (default).')
    mode.add_argument('--apply', action='store_true', help='Populate missing windows one source at a time.')
    parser.add_argument('--snapshot', help='Restrict preparation or checking to this pinned snapshot.')
    args = parser.parse_args()
    try:
        result = prepare_existing_windows(PostgresWorkflowDocumentRuntimeStore(), apply=args.apply,
                                          snapshot_id=args.snapshot)
    except Exception as exc:
        code = exc.code if isinstance(exc, ConsoleError) else 'annotation_source_readiness_unavailable'
        print(json.dumps({'status': 'failed', 'error': code}), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0 if result['status'] == 'ready' else 2


if __name__ == '__main__':
    raise SystemExit(main())
