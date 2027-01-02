"""Gestopte documentimport. Geef ook bij oude aanroepen de herstelroute."""
from pathlib import Path
import sys

if __package__:
    from .migrate_workflow_cutover_postgres import main
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from migrate_workflow_cutover_postgres import main


if __name__ == "__main__":
    raise SystemExit(main())
