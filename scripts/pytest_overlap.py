"""Optional local diagnostics. A phase is comparable only with complete JUnit results."""
import hashlib
import json
import os
import subprocess
import sys


def collection_context():
    revisions = subprocess.check_output(
        ["git", "rev-parse", "HEAD", "origin/main"], text=True).splitlines()
    environment = json.dumps([sys.executable, sys.version, dict(os.environ)], sort_keys=True)
    fingerprint = hashlib.sha256(environment.encode()).hexdigest()
    return [*revisions, fingerprint]


def pytest_collection_finish(session):
    # JUnit classname flattens directories, modules and classes. Preserve nodeid verbatim.
    try:
        context = collection_context()
    except (OSError, subprocess.CalledProcessError):
        return
    for item in session.items:
        item.user_properties.append(("metis_overlap", json.dumps(
            [item.nodeid, len(session.items), *context])))
