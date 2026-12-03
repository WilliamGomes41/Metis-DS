"""Reproduce the two-revision Chromium/PostgreSQL benchmark on loopback."""

import argparse
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen


def start_trial(checkout, env, directory, label, size, runner):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    run_env = {
        **env,
        "PYTHONPATH": os.pathsep.join(
            filter(None, (str(checkout), str(SCRIPTS), env.get("PYTHONPATH")))
        ),
        "CLICK_TAG": label,
        "CLICK_DOCS": str(size),
        "PORT": str(port),
    }
    with (directory / (label + ".server")).open("w") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "trialapp:fixture_application",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--no-access-log",
            ],
            cwd=checkout,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=run_env,
        )
        try:
            url = f"http://127.0.0.1:{port}/fixture/state"
            for _ in range(120):
                if process.poll() is not None:
                    raise RuntimeError(f"{label} fixture stopped during startup")
                try:
                    with urlopen(url, timeout=1) as response:
                        if response.status == 200:
                            break
                except (TimeoutError, URLError):
                    time.sleep(0.5)
            else:
                raise RuntimeError(f"{label} fixture startup timed out")
            with (directory / (label + ".jsonl")).open("w") as results:
                subprocess.run(
                    ["node", str(SCRIPTS / runner)],
                    cwd=checkout,
                    env=run_env,
                    stdout=results,
                    check=True,
                )
        finally:
            process.terminate()
            try:
                process.wait(timeout=45)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


SCRIPTS = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument(
        "artifacts", type=Path, help="Local scratch directory outside both checkouts"
    )
    parser.add_argument(
        "--samples", type=int, default=40, help="Per size/cache/worker combination"
    )
    parser.add_argument("--label", choices=("both", "before", "after"), default="both")
    parser.add_argument(
        "--historical-first",
        action="store_true",
        help="For a candidate with the historical backfill, measure one first cold-browser click after preparing the restored target.",
    )
    args = parser.parse_args()
    baseline, candidate, directory = (
        path.resolve() for path in (args.baseline, args.candidate, args.artifacts)
    )
    if args.samples < 1:
        parser.error("--samples must be positive")
    if any(directory.is_relative_to(path) for path in (baseline, candidate)):
        parser.error("Choose a private scratch directory outside the checkouts.")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    env = {
        **os.environ,
        "PYTHON": sys.executable,
        "CLICK_DATA": str(directory),
        "CLICK_N": str(args.samples),
    }
    for name in (
        "OPENAI_API_KEY",
        "AZURE_OPENAI_API_KEY",
        "METIS_LLM_API_KEY",
        "METIS_LLM_MODEL",
    ):
        env.pop(name, None)
    # This file only authenticates disposable synthetic users on loopback.
    credential = directory / "fixture-auth"
    if not credential.exists():
        with os.fdopen(
            os.open(credential, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
        ) as handle:
            handle.write(secrets.token_urlsafe(27))
    env["FIXTURE_PASSWORD"] = credential.read_text()
    state = directory / "postgres-state.json"
    pg_env = {**env, "METIS_TEST_POSTGRES_STATE_FILE": str(state)}
    started = subprocess.run(
        ["bash", "scripts/test_postgres.sh"],
        cwd=baseline,
        env=pg_env,
        check=True,
        capture_output=True,
        text=True,
    )
    env["METIS_TEST_POSTGRES_DSN"] = started.stdout.strip()
    try:
        if not (directory / "seed" / "done").exists():
            with (directory / "seed.log").open("w") as log:
                subprocess.run(
                    [sys.executable, str(SCRIPTS / "seed.py")],
                    cwd=baseline,
                    env={
                        **env,
                        "PYTHONPATH": os.pathsep.join(
                            filter(
                                None,
                                (str(baseline), str(SCRIPTS), env.get("PYTHONPATH")),
                            )
                        ),
                    },
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    check=True,
                )
        if args.historical_first:
            label = "first-after-preparation"
            if (directory / (label + ".jsonl")).exists():
                raise RuntimeError(f"{label} already exists in this scratch directory")
            start_trial(
                candidate,
                {**env, "CLICK_PREFILL": "1"},
                directory,
                label,
                27,
                "click.cjs",
            )
            return
        tags = []
        for label, checkout in (("before", baseline), ("after", candidate)):
            if args.label not in ("both", label):
                continue
            for size in (1, 27):
                tag = f"{label}-{size}"
                if (directory / (tag + ".jsonl")).exists():
                    raise RuntimeError(
                        f"{tag} already exists. Choose new scratch output for a rerun."
                    )
                start_trial(checkout, env, directory, tag, size, "click.cjs")
                tags.append(tag)
            start_trial(checkout, env, directory, f"{label}-late", 27, "late.cjs")
        subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / "report.py"),
                *tags,
                "--require-samples",
                str(args.samples),
                "--csv",
                str(directory / ("clicks-" + args.label + ".csv")),
            ],
            env=env,
            check=True,
        )
    finally:
        if state.is_file():
            subprocess.run(
                ["bash", "scripts/test_postgres.sh", "--stop", str(state)],
                cwd=baseline,
                env=pg_env,
                check=True,
                capture_output=True,
            )


if __name__ == "__main__":
    main()
