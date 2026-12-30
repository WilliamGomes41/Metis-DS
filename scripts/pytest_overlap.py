"""Optional local diagnostics. A phase is comparable only with complete JUnit results."""
import hashlib
import json
import os
import subprocess
import sys


def collection_context(config):
    revisions = subprocess.check_output(
        ["git", "rev-parse", "HEAD", "origin/main"], text=True).splitlines()
    inputs = dict(os.environ)
    # tests/conftest.py can assign a different disposable port per process.
    # Compare the requested DSN only when the managed server is still in use.
    state = getattr(config, "_metis_postgres_state_dir", None)
    if (inputs.get("METIS_LOCAL_WORKERS") in {"3", "4"} and inputs.get("METIS_MEASURE_OVERLAP") != "1"
            and state is not None and (state / "state.json").is_file()):
        key = "METIS_TEST_POSTGRES_DSN"
        if inputs.get(key) != config._metis_postgres_dsn:
            raise ValueError("Unexpected change to disposable PostgreSQL connection")
        if config._metis_previous_dsn is None:
            inputs.pop(key)
        else:
            inputs[key] = config._metis_previous_dsn
    environment = json.dumps([sys.executable, sys.version, inputs], sort_keys=True)
    fingerprint = hashlib.sha256(environment.encode()).hexdigest()
    return [*revisions, fingerprint]


def pytest_collection_finish(session):
    # JUnit classname flattens directories, modules and classes. Preserve nodeid verbatim.
    try:
        context = collection_context(session.config)
    except (OSError, subprocess.CalledProcessError):
        return
    for item in session.items:
        item.user_properties.append(("metis_overlap", json.dumps(
            [item.nodeid, len(session.items), *context])))
