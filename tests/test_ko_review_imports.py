"""KO review projections also run outside the HTTP and persistence adapters.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from pathlib import Path
import subprocess
import sys


def test_review_signals_and_receipt_link_without_console_dependencies():
    # A fresh interpreter avoids cached imports from the test application's setup.
    subprocess.run([sys.executable, "-c", """
import sys
for package in ('fastapi', 'azure', 'msal', 'psycopg', 'fitz', 'pymupdf'):
    sys.modules[package] = None

from src.review.ko_review_page_v1 import _completeness_signals
from src.review.ko_receipt_ui_v1 import receipt_location

signal = {'metadata': {'admission': {'signals': ['incomplete_sentence']}}}
assert 'De uitspraak lijkt een afgebroken zin.' in _completeness_signals(signal)
assert receipt_location('/review', 'A', 'B') == '/review?receipt_interaction=A&receipt_object=B'
"""], cwd=Path(__file__).resolve().parents[1], check=True)
