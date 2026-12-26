# Metis — agent instructions

## Goal

Metis turns source documents into traceable knowledge for human review, controlled publication and retrieval.
Follow the existing hierarchy: [PROTOCOL.md](PROTOCOL.md) → acceptance tests → code. Start and track Metis work in Linear, team `MET`. Set a Linear project before any implementation starts. Keep code, PRs, review, CI/CD and technical evidence in GitHub.

The [target architecture](docs/architecture/doelarchitectuur.md) is a proposal for evaluation after stabilization. It grants no implementation authority and leaves structural changes open for a separate decision.

## Where to look

- `src/`: application and pipeline; `tests/` and `data/fixtures/`: checks and safe examples; `db/migrations/`: schema changes; `docs/`: contracts and runbooks.
- Before implementation, follow the [execution contract](docs/agents/execution-contract.md) and [Metis Engineer profile](.github/agents/metis-engineer.agent.md): one explicitly assigned Linear work item in a project and eligible for execution under the current tracker rules.
- Classify as Class A, Class B or Class C and state `Rewrite risk: none | high` under [continuous development](docs/agents/continuous-development.md). Use the lightest process that safely proves the promise.
- For shared extraction/review/retrieval/semantic/persistence or cross-layer Class B behavior, follow the [program-design gate](docs/agents/continuous-development.md#class-b-program-design-gate). For Class B changes creating or mutating durable domain state, apply the [Stateful Class B domain-first overlay](docs/agents/continuous-development.md#stateful-class-b-domain-first-overlay) before VSA.
- Class A issues MUST also follow `docs/agents/lifecycle-vsa.md` in full. Read the [lifecycle contract](docs/agents/lifecycle-vsa.md) before implementation; high rewrite risk requires its existing mitigation and adversarial review.
- Before extraction, pre-review formation (including providers, selection/evidence binding and Admission), review, publication or persistence work, read the [domain owner and proof map](docs/agents/abstraction-boundaries.md), including its single-candidate-creator rule. Reuse those operations instead of adding parallel authorities.
- Read [domain context](docs/agents/domain.md) for the affected area. Use the [issue tracker instructions](docs/agents/issue-tracker.md), [triage labels](docs/agents/triage-labels.md) and [GitHub–Linear handoff](docs/agents/linear-github-handoff.md). Until the direct Linear PR check is active, use a registered GitHub issue solely for the existing PR check.

## Verify

For Classes A, B and C, the trusted prepare step runs these local checks before opening a PR. Use individual commands for diagnosis only.

```sh
python scripts/repository_preflight.py
python scripts/release_control_preflight.py --base origin/main
python -m compileall -q src tests
python scripts/check_architecture_boundaries.py
python -m pytest -q tests/test_architecture_invariants.py
```

Also run focused tests for the changed behavior and its failure cases. Select explicit test files or node IDs. Keep all applicable lifecycle, recovery, browser, test-map and move checks. Routine local verification has a five-minute budget across the checks in prepare. Preview move selection with --list. A broad selection requires a specific failure risk in METIS_LOCAL_RISK before execution. Record the risk in the handoff. A reason never extends the deadline. On timeout, stop, report the expensive phase and resolve its cause. Incomplete evidence blocks push.

GitHub Actions runs the full suite in parallel for the PR. Only repeat the full suite locally when a specific problem requires it (for example, reproducing a failure that depends on suite order). Record the reason before starting and include it in the PR. A local run cannot replace required CI on the current revision.

For console/PostgreSQL tests, first run `bash scripts/test_postgres.sh`; never count PostgreSQL skips as passing proof.
For setup and test-database configuration, use [STACK_SETUP_BASELINE.md](docs/STACK_SETUP_BASELINE.md).

### Mandatory local pre-push hook

Before every agent push and before opening a PR, follow the [agent proof procedure](docs/change-contracts/1340-agent-control.md). Enable the executable repository hook with `git config --local core.hooksPath .githooks` in the agent clone. Preserve any existing hooks. Never bypass the hook or manufacture an assignment file.

1. Review each Linear criterion against its exact test and the behavior it proves. Resolve gaps first. Use an independent session for the required counterexample.
2. Run `python -m scripts.agent_proof prepare MET-… /path/to/worktree` from the trusted installation. It runs the baseline checks and combines move and mapped tests without tracker credentials, checks off proven criteria in Linear and reads them back. Only explicit `after-deploy` observations stay open. Report those separately.
3. Push the same commit within 15 minutes without tracker credentials. The hook validates confirmation, checked revision, base, test environment and saved JUnit evidence. Repeat prepare if any of these change. Stop on any missing evidence, registration failure or changed assignment. Repeat preparation after changes. Keep the additional checks below.

### Before pushing changes to Python, browser routes, fixtures or assets

After committing, fetch the PR base. Prepare includes the move check for every push. Do not separately rerun it. Preview with `python scripts/check_move_tests.py --base origin/main --list`. Use the actual remote base for other targets. Push only the checked commit after a successful run. Fix failures and missing or skipped evidence first. Record the command, SHA and results in the handoff.

Use `--list` only to preview the selection. Configure PostgreSQL as above and set `METIS_BROWSER_EXECUTABLE` and `METIS_PLAYWRIGHT_MODULE` for Chromium tests. The scan follows changed Python signatures, direct callers, aliases, patches, fixture references, literal routes and browser scripts. For modules in the characterization baseline, set `METIS_CHARACTERIZATION_PYTHON` to a Python 3.12 interpreter with the CI dependencies. The check compares branch coverage and source fingerprints without updating the baseline.

For a change confined to ConsoleError handlers within existing GET or POST routes, prepare can replace URL-only matches with a changed, mapped HTTP test. Each affected method and path must return both 401 and 403 in the mapped tests. Missing responses block verification. Changed scripts, fixtures, non-route dependencies and characterization remain required. Include characterization in the estimate. Split unrelated harness changes into separate work before retrying an oversized plan. The standalone preview without a test map shows the broader selection.

Review the selection against the diff. Run additional tests for dynamic imports, generated URLs, indirect callers and runtime asset loading. A matched reference alone cannot establish behavioral coverage. Selection supplements the required checks and CI.

## Done means evidence

Report the actual check results and tested commit, remaining uncertainty and next step. For UI changes, add rendered/browser evidence at relevant widths.
A missing or failed required check is not PASS. Do not weaken or delete tests to hide a regression; justify actual contract changes.
Record evidence and the session handoff under the [GitHub–Linear contract](docs/agents/linear-github-handoff.md). A merge alone does not prove deployment or acceptance. Done in Linear = merged on main; deployment/acceptance = label `live`. The deployment operator sets the label `live` after post-deploy proof.
Merge only after the required CI checks pass, blocking review findings are resolved, and William gives his literal GO for the exact PR head.

## Stop and surface the decision

Stop before implementation when required domain, authority, lifecycle, migration, recovery or rewrite-risk decisions are missing, or the change exceeds its assigned scope; follow the [execution contract](docs/agents/execution-contract.md).
Do not merge your own PR. Production, Azure, permission or secret changes require the existing explicitly approved scope.
Every console deployment MUST follow `docs/agents/deployment-protocol.md`; read the [deployment protocol](docs/agents/deployment-protocol.md) before proposing or executing deployment steps.

## Skills

For complex or multi-phase work, read [skill-dispatcher](.agents/skills/skill-dispatcher/SKILL.md) before substantive work. For bug repairs, normally select `diagnosing-bugs` and `risk-proportional-verification` from the available catalog.
Read the selected skill before using it; choose only what the task needs. Skills grant no extra authority. Report missing tools and continue independently executable work without claiming the missing capability ran.

| Skill / collection | When to use |
| --- | --- |
| [Impeccable](.agents/skills/impeccable/SKILL.md) | Agents MUST read and apply it for every frontend creation or change without the user naming it. Follow the [Metis integration](docs/agents/impeccable.md). |
| [pstack (Poteto)](docs/agents/shared-skills.md) | Explicit requests for how/why, impact or a decision trail; use `principle-explain-the-number` before reporting or acting on measured numbers. |
| [Emil Kowalski](docs/agents/emil-design-skills.md) | Relevant interaction detail, worst-case data or phone behavior; motion-opportunity analysis is read-only. Complements mandatory Impeccable. |
| [Stitch](https://github.com/WilliamGomes41/stitch-skills) | Compare variants before implementing new screens or substantial redesigns. Requires an installed plugin and MCP/account connection; see the [shared skill index](docs/agents/shared-skills.md#external-stitch-plugin). |
| [Matt Pocock](.agents/skills/improve-codebase-architecture/SKILL.md) | Only on an explicit request for an architecture survey; do not start unsolicited scans or refactors. |
