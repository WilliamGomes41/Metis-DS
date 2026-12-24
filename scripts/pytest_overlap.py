"""Optional local diagnostics. A phase is comparable only with complete JUnit results."""
import hashlib
import json
import os
import subprocess
import sys


def pytest_collection_finish(session):
    # JUnit classname flattens directories, modules and classes. Preserve nodeid verbatim.
    try:
        revisions = subprocess.check_output(
            ["git", "rev-parse", "HEAD", "origin/main"], text=True).splitlines()
    except (OSError, subprocess.CalledProcessError):
        return
    environment = json.dumps([sys.executable, sys.version, dict(os.environ)], sort_keys=True)
    fingerprint = hashlib.sha256(environment.encode()).hexdigest()
    for item in session.items:
        item.user_properties.append(("metis_overlap", json.dumps(
            [item.nodeid, len(session.items), *revisions, fingerprint])))
