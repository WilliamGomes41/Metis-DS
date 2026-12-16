# Repository conventions

## Repository role

This repository is the authoritative source for application code, schemas, deterministic transforms, tests, safe fixtures, configuration templates and technical documentation.

It is **not** the authoritative store for canonical clinical source binaries, production secrets, runtime databases or externally supplied reviewer workbooks.

## Directory contract

| Path | Purpose | Source controlled |
|---|---|---|
| `src/` | Application and pipeline code | yes |
| `schemas/` | Versioned data contracts | yes |
| `config/` | Safe configuration and templates | yes |
| `data/` | Specs, manifests, golden/holdout definitions and safe fixtures | yes |
| `tests/` | Automated regression tests | yes |
| `docs/` | Protocol and technical documentation | yes |
| `docs/history/` | Historical reports and inert source snapshots; not runtime or steering documents | yes |
| `db/` | Database schemas/migrations | yes |
| `examples/` | Safe client examples | yes |
| `scripts/` | Build, audit and repository tooling | yes |
| `experiments/` | Reproducible experiments and their verification records | yes |
| `evidence/` | Executable probes, measurements and historical audit records | yes |
| `output/` | Selected service inputs, evaluation reports and historical pilot artifacts | selected files |
| `output/runtime/` | Local runtime state | no |
| `sources/private/` | Canonical source binaries if mounted locally | no |

## Documentation layout

The repository root is the operating surface: `PROTOCOL.md`, `README.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `SECURITY.md`, plus code, config and build files. The steering hierarchy remains `PROTOCOL.md → acceptatietests → code`. Start and track open work in a [Linear project](agents/issue-tracker.md). Current implementation progress is read from merged code, tests, CI and commit history on `main`. `docs/history/` holds one-off step, audit and repair writeups; those files do not add a steering layer and must not be treated as current steering documents.

## Data, experiments and generated output

Keep the following paths stable. The same directory can serve several purposes.

- [Data](../data/) includes source manifests, the registry and audit inputs. Use reviewed fixtures for automated tests, golden and holdout sets for evaluation, and preserve the approval manifests in `data/assurance/` alongside the exact protocol versions they identify.
- [Schemas](../schemas/) are versioned contracts for knowledge objects, raw fragments and proposals. The console, HTML extractor and [protocol tests](../tests/test_protocol_v2.py) select specific versions. Older versions and the example remain available to existing consumers.
- [Bend](../experiments/bend/) contains the experiment, proof scripts and recorded results. The [Bend workflow](../.github/workflows/bend-proof.yml) uses this layout. Its D5 check reads the saved evidence.
- [Evidence](../evidence/) includes scripts run by the [source processing workflow](../.github/workflows/source-processing-proof.yml) and inputs to the [performance audit](../tests/characterization/check_performance_audit_20261107.py). Preserve relative paths, hashes and original measurements.
- [Output](../output/) contains four [service image inputs](../tests/check_image_inputs.py) under `v2/` used by the local inspection service. The [vector](../scripts/run_vector_retrieval_v1.sh) and [hybrid](../scripts/run_hybrid_retrieval_v1.sh) evaluations also read tracked fixtures and reports. [Publication verification](../output/verify-this/1293/) preserves historical results.

Keep local state under `output/runtime/` untracked. Tests must run from a clean checkout without locally generated reports or historical pilot output. [Git exclusions](../.gitignore) cover named CI reports. For new reports, use a temporary directory or a CI artifact. Run legacy scripts that overwrite tracked reports in a disposable checkout, since Git still records changes to tracked files.

## Releases

Application versioning follows semantic versioning where practical:

- patch: implementation repair without contract change;
- minor: backward-compatible feature or API extension;
- major: breaking external contract.

Protocol, schema and clinical knowledge versions remain independently versioned and must not be inferred from the application version.

## Repository and branch protection

The authoritative remote is [WilliamGomes41/Metis-DS](https://github.com/WilliamGomes41/Metis-DS), with `main` as its default branch.

**G1-doelchecks** zijn `test` en `handoff-contract`.

**Tijdelijke G1-checks** zijn `test (3.12)` en `test (3.13)`. Ze geven de
uitslag van `test` door tijdens de overstap.

Changes go through feature branches and pull requests. Gate G1 protects
against force-pushes and branch deletion and requires a pull request with
successful checks and resolved review threads. A fresh native ruleset readback
establishes which checks GitHub currently enforces.

The strengthening plan for `handoff-contract` and resolved review threads is in
[#1087 — native merge policy](change-contracts/1087-native-merge-policy.md).
The snapshot validator and test-check cutover are in
[#1135 — one test check](change-contracts/1135-single-required-test.md).
