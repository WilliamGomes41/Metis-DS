# Contributing

## Branches

- `main`: protected baseline; only tested changes should land here.
- `feature/<short-name>`: new functionality.
- `fix/<short-name>`: defect repair.
- `protocol/<short-name>`: schema, governance or protocol changes.

## Required checks before merge

Follow the [local verification sequence](AGENTS.md#verify) before opening a PR.
It includes `python scripts/repository_preflight.py`, `python scripts/check_architecture_boundaries.py`,
the release preflight, compilation, architecture tests and focused tests for the change.
GitHub Actions runs the full suite. All required checks must pass before merge.

`scripts/release_control_preflight.py` names the Metis skill checks (`scope/belofte`, `opslag`, `beschikbaarheid`, `toegang`, `kwaliteit`, `metrics`, `slop`, `releasebewijs`) as `required` or `n.v.t.` from changed paths. CI must run this mapping after `repository_preflight.py` and must fail when a `required` category has no matching test marker or evidence path. Do not drop that step from `.github/workflows/ci.yml`; the skill names the checks so they cannot be forgotten. Product categories (`opslag`–`metrics`) stay `n.v.t.` until a product path is in the diff. Markers and `# release-control-evidence:` comments are metadata pointing at those concrete checks; they are not live-release evidence.

Agent contract owners and the bounded import rules are documented in `docs/agents/abstraction-boundaries.md`. The dependency check uses only the Python standard library. Do not disable it to introduce a second extraction, review, or publication authority; review the relevant contract first. Existing behavioral tests still prove runtime semantics.

## Commit convention

Use short imperative messages, for example:

- `feat: add HTML source locator support`
- `fix: block relation-level false positives`
- `test: add numeric constraint regression`
- `docs: update protocol v2.1 delta`
- `chore: establish repository baseline`

## Documentation

Keep the repository root as the operating surface. Historical step, audit and repair writeups belong in `docs/history/`, not the root. Do not add another steering layer; the hierarchy remains `PROTOCOL.md → acceptance tests → code`. Start and track work in a Linear project in team `MET`. Follow the [issue tracker instructions](docs/agents/issue-tracker.md) for the temporary GitHub registration required by the PR check. Read current progress from merged code, tests, CI and commit history on `main`.

## Safety rules

Do not commit:

- API keys, passwords or connection strings;
- real tenant secrets;
- local SQLite/runtime state;
- canonical PDF/DOCX source binaries;
- reviewer spreadsheets;
- private keys or certificates.

Canonical source binaries belong in the controlled source store (Azure Blob Storage in the target architecture), not in Git.
