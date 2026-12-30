# Reusing Metis domain contracts

This is a code navigation and dependency contract. Lifecycle semantics remain in
`docs/agents/lifecycle-vsa.md`; change classification and domain-first design remain
in `docs/agents/continuous-development.md`. Do not duplicate those rules here.

## Find the existing owner before editing

| Behavior | Existing owner to inspect | Relevant proof |
| --- | --- | --- |
| PDF extraction and accepted source representation | `src/vorming/docling_pdf_v1.py::extract`, `src/vorming/docling_contract_v1.py::translate` and `stored_fragments`; SDK execution in `src/docling_worker_v1.py` | `tests/test_docling_contract_v1.py` |
| Source reconstruction for subsequent review or repair | `src/review/source_views_v1.py::_read_source_fragments` and `src/operations_console_v1.py::OperationsConsole._fragments_and_spec` | `tests/test_docling_contract_v1.py` |
| Canonical hashes and review snapshot identity | `src/integrity_kernel.py::compute_canonical_object_hash` and `exact_review_snapshot_hash` | `tests/test_architecture_invariants.py` |
| Candidate eligibility and admission | `src/vorming/candidate_eligibility_v1.py::assess_candidate_eligibility`; `src/vorming/admission_gate_v1.py::admit_candidate` and `apply_admission_gate` | `tests/test_v230_phase1_admission_gate.py` |
| Derived review obligations | `src/review/review_duty_v1.py::review_duty_for` and `review_duty_counts` | `tests/test_v219_review_duty_queue.py` |
| Readiness versus authorized publication | `src/publication/publication_readiness_v1.py::PublicationReadinessMixin.publication_readiness` and `consider_publish`; `src/publication/durable_publication_console_v1.py::DurablePublicationConsole._publish_locked` | `tests/test_vsa_code_boundaries_v1.py`, `tests/test_vsa_publish_document_v1.py` |
| Production serving authority | `src/publication/azure_authoritative_publication_console_v1.py::AzureAuthoritativePublicationConsole._verify_publication_sources`; composition in `src/console_asgi.py` | `tests/test_azure_blob_publication_authority_v1.py`, `tests/test_publication_registry_serving_authority_v1.py` |
| Settings insight room (tabs over telemetry, quality, documents, checks) | `src/settings/insight_v1.py`; quality measurement owner `src/settings/quality_metrics_app_v1.py::quality_view` | `tests/test_insight_v1.py` |
| Operational telemetry, correlation and diagnostics | `src/telemetry/` (hub, errors, analysis, playbook, page); producers `src/request_diagnostics_v1.py`, `src/console_performance_v1.py`, `src/structured_logging_v1.py` | `tests/test_telemetry_v1.py`, `tests/test_request_diagnostics.py`; naslag `docs/telemetry/README.md` |
| Durable workflow commits and concurrent object writes | `src/workflows/workflow_transaction_v1.py::workflow_transaction`; `src/workflows/workflow_document_concurrency_v1.py::PostgresConcurrentWorkflowDocumentStore.write_bundle` | `tests/test_workflow_transaction_v1.py`, `tests/test_workflow_postgres_concurrency.py` |

These are entry points for investigation, not an exhaustive writer/reader map.
Follow callers, mixin method resolution, runtime overrides, and supported storage
topologies for the assigned change. A function named `consider_publish` is not
permission to bypass `publish` or the durable publication boundary.

## Hard invariant: one deterministic candidate creator before human review

Until human review, deterministic materialisation MUST be the sole KnowledgeCandidate creator. Reuse `src/vorming/knowledge_materialisation_v1.py::materialise_knowledge_candidates`; no provider, selection, evidence-binding, transformation, Admission, retry, or recovery path may introduce a second candidate creator.

- Providers and selection/evidence-binding code MUST return proposals, validated source references, assessments, or failure findings. They MUST NOT independently assign candidate identity, reconstruct canonical candidate text, or create an alternative candidate/source mapping.
- Deterministic materialisation alone owns candidate text, candidate identity, and the candidate's source mapping. Transformation and Admission MAY validate, project, enrich non-authoritative metadata, or reject its output; they MUST NOT independently create, rewrite, split, merge, or silently repair a candidate. A necessary selection correction MUST return through the existing selection and deterministic materialisation path.
- Rejection MUST preserve source work and recovery findings under the existing persistence contracts. It MUST NOT trigger a fallback candidate creator.
- Changes touching these paths MUST prove that evidence binding preserves materialised candidate text, identity, and source mapping, and that every supported pre-review route uses the same creator. Existing source reconstruction remains the owner of the source representation; it is not a second candidate creator.
- Human review permissions remain governed by the existing review/revision contracts. This pre-review invariant grants no additional review or publication authority. An apparent need to violate the invariant MUST be surfaced as a domain-design conflict before implementation; agents MUST NOT weaken or bypass it autonomously.

## Use the smallest appropriate workflow

1. Classify the change and rewrite risk under the existing development model.
2. Read the relevant owner and its current tests; trace the actual execution path.
3. State the named invariant or duplicated decision the change addresses. For a
   stateful change, apply the existing domain-first fields before choosing a slice.
4. Reuse the existing domain operation. If it cannot express the behavior, explain
   why before extending it. Do not add generic status setters or a second gate.
5. If adding an abstraction, give it a domain responsibility, a narrow input/output
   contract, and one observable proof. Preserve relevant route and source differences.
6. Run the dependency check and the tests appropriate to the change. Update this
   map when a listed owner moves; do not fix a failing check with a blanket exception.

The existing `.agents/skills/improve-codebase-architecture/` skill remains an
explicitly invoked survey tool. Ordinary changes use this map and the development
model; no separate personal skill installation is required.
The companion vocabulary skills `codebase-design` and `grilling` live upstream
at https://github.com/mattpocock/skills; check availability before claiming to use them.

## Enforced dependency boundaries

`python scripts/check_architecture_boundaries.py` scans every Python file under
`src/`, including imports inside functions and conditional branches.

- Use `src/integrity_kernel.py::stable_hash` for canonical JSON identity. The
  checker follows `json.dumps` through simple aliases, UTF-8 encoding,
  concatenation, `join` over lists, tuples, generators and `map(json.dumps, rows)`, and
  parameters of local or imported SHA-256 helpers. Binary checksums remain
  valid. Each entry in `LEGACY_JSON_HASHES` permits one historical expression.
  The semantic transform hashes ordered records reserialized as UTF-8 JSONL
  with sorted keys, default spaces, unescaped Unicode and a LF after **each**
  record. Original whitespace and line endings disappear during parsing.
  See `test_source_extract_hash_replays_jsonl` in `tests/test_t7_creator_cut.py`.
  Trace and diagnostic configuration hashes retain escaped JSON with spaces.
  The evidence export compares envelopes before and after a read. The view
  check store uses its persisted context fingerprint to deduplicate requests.
  See `tests/test_historical_hash_replay.py` and `tests/test_view_check_postgres.py`.
  The checker follows arguments into hash wrappers. It does not infer JSON
  from return values of serializer helpers or resolve dynamic dispatch.
- Only `src/docling_worker_v1.py` may import `docling` or `docling_core`. Other
  product modules may not import the worker itself; the controller starts it as
  a subprocess. Failure
  prevented: importing the heavyweight SDK into the API process bypasses the
  bounded worker and breaks the lightweight runtime dependency contract.
- `docling_contract_v1`, `integrity_kernel`, `candidate_eligibility_v1`,
  `object_taxonomy_v1`, and `recommendation_semantics_v1` may not directly import
  HTTP frameworks/clients, database/cloud SDKs, or the listed application/storage
  adapters. Failure prevented: a reusable validation/identity contract starts
  depending on deployment, credentials, or an HTTP application to evaluate data.

The rule lists live in the checker rather than a second policy configuration.
Regression tests inject invalid dependencies and check that the scanner rejects
them. CI runs the scanner before the product test job.

This is a static direct-dependency check. It resolves ordinary and relative
imports and literal `importlib.import_module`/`__import__` calls, including common
aliases. It does not prove transitive purity, prohibit every possible reflection
mechanism, or validate state transitions. Runtime authorization, source fidelity,
transactions, recovery, and publication invariants still require their existing
domain checks and behavioral tests.

`OperationsConsole` is backend orchestration despite its name; `console_asgi.py`
is the composition root. Do not ban imports merely because a module contains
the word console. HTTP/session presentation may not become a new durable authority.

## Unused and late imports

Run `python scripts/check_ruff_imports.py --base origin/main --list` with the
development dependencies installed. PR CI checks production Python with the
same pinned Ruff on both trees. It counts even inline suppressions and reports
existing F401 and E402 by module. Removed imports give no credit for new names
or other modules. New public re-exports should be explicit, e.g. via `__all__`.
Review callers, side effects and import order before removing old findings.
For example, the Azure blob import in `g2_source_store` probes availability.

## Imports inside functions

Run `python -I scripts/verify_local_imports.py` during development, even before
staging new files under `src/`. It reads the checker and inventory from
`origin/main` by default. Use `--base <commit>` to pin both to a trusted commit.
The local pre-push checks run this command first with the verified base.
A missing base or checker blocks verification.
Add `--list` to see the file, qualified scope and imported names. The
`architecture-boundaries` PR job compares the merge result with the event's
base commit. The same checker reads both trees. After its first rollout CI
loads the checker itself from that base. There is no editable allowance file.
A deletion reduces the next base automatically.

Under `src/`, each Python `import` or `from` statement inside a function
counts once, including async functions, nested definitions and conditional
branches. The scope includes enclosing classes and functions. A class at
module level is outside the count. Relative imports and statements importing
`src` or a submodule count as internal. Other imports are reported separately
and have the same protection. At c0baf50d the totals were 1,335 internal
statements in 154 files and 114 other statements (1,449 in 169 files overall).

CI compares multiplicities by path, qualified scope, import form and source
module, then by each imported name. Reordering names, changing a local alias
or shifting lines is neutral. Copying an import, appending a name, splitting
a statement or moving it to another function can introduce a new entry even
when the total falls. Move dependencies to module scope where possible.
The independent cycle check still covers local imports and literal dynamic
imports. This inventory counts static statements only.

### Existing reasons to defer loading

These cases remain counted. The reasons apply only to their existing uses
and grant no allowance for new imports.

| Location | Reason |
| --- | --- |
| `src/docling_worker_v1.py::convert` | Load Docling in the isolated worker after version and model checks. |
| `src/g2_source_store.py::azure_blob_sdk_available` and `src/g2_source_store.py::load_azure_blob_sdk` | An absent optional Azure SDK must yield the existing availability result or controlled error. |
| `src/cli.py::_production_console_app` | Apply command-specific storage and runtime settings before importing the console composition. |
| `src/request_diagnostics_v1.py::AzureTelemetry.__init__` | Set telemetry controls before loading exporters and SDK providers. |

## Tests coupled to Python implementation text

Run `python scripts/check_test_sources.py --base origin/main --list` to see
the same locations as the PR job. For each match the report shows its class,
file, qualified function, detection rule and assertion lines. Lines help
navigation only. The comparison uses file, scope, source expression and the
assertion AST with multiplicity. Formatting and line shifts are neutral.
A renamed test that still compares implementation text, a duplicate assertion
or a replacement elsewhere introduces a new entry. After a deletion merges,
the next base no longer permits that entry. CI uses the base checker once
installed. No allowance file is maintained by contributors.

The static scan follows `inspect.getsource` (including aliases) and
`read_text` on recognizable Python paths through assignments, basic file
readers, string operations and comprehensions into `assert`. It counts each
test definition once across assertions and parameter sets. A label in an
HTTP response or exported data is a functional check. Looking for the same
label in the Python template is an implementation check. Structural checks
via `ast.parse` remain valid. The scan does not execute tests, infer arbitrary
helper behavior or track all possible paths through branches and mutations.

### Reviewed baseline on 26c2076d

| Category | Unique definitions | Assertions |
| --- | ---: | ---: |
| Implementation comparisons | 54 | 177 |
| Intentional architectural contracts | 12 | 22 |
| Helper functions, outside the test count | 2 | 3 |

Seven tests use `getsource` in five files. The other 59 test definitions use
`read_text`. Keep dependency boundaries, mandatory ownership, retired entry
points and explicit migration boundaries separate from the replacement queue.
The reviewed names in `CONTRACTS` only classify results. Additional text
assertions there also require replacement with structural or behavioral proof.

For the first behavioral replacements, inspect the SQL assertions in
`tests/test_publication_registry_serving_authority_v1.py` and the audit
exception check in `tests/test_publish_refusal_audit_v1.py`. The two helpers
are `_refused_partial_configurations` in `tests/test_workflow_remaining_cutover_v1.py`
and `_console` in `tests/test_t12_publication_readiness_authority.py`. The
latter contains two unreachable assertions after a return on the baseline.
They provide no executed evidence.

## Module responsibilities in production Python

Run `python scripts/check_module_boundaries.py --base origin/main --list`
from a checkout with the base commit available. Each module row gives its
path, layer, physical lines, function count and distinct external areas.
BASE rows locate inherited exceptions. NEW rows include the allowed value
and a repair direction. A line number is for navigation only.

### Baseline and limits

On f082f037 the scan covers 321 Python files under src, including package
initializers. The 95th percentiles (Python statistics.quantiles, n=20,
exclusive) are 917.9 lines and 32.9 definitions. Round up to 1,000 lines
and 35 functions to leave room for ordinary edits near that percentile.
Count methods, nested functions and async definitions, excluding lambdas.
Count each other first-level src directory once, and top-level files as
one shared area called root. 315 modules use at most four other areas.
Use four as the breadth limit. On this baseline 13 files exceed the line
limit, 12 exceed the definition limit and six exceed the breadth limit.
These groups overlap. Each limit applies independently.

Size is a review signal. For example, console_asgi.py registers routes
and constructs adapters across seven areas in 274 lines. Its existing
breadth is retained. The canonical publication PostgreSQL adapter has
1,506 lines serving one storage authority. In contrast a ten-line review
rule importing a database driver already crosses a layer boundary.

### Dependency policy

| Caller | Allowed direct dependencies | Repair for other dependencies |
| --- | --- | --- |
| Domain (default) | Domain and shared contracts | Accept data or an injected operation |
| Storage | Domain and storage | Return data to the caller for rendering |
| Presentation | Domain and presentation | Call the owning operation for data |
| Composition | All layers for wiring | Keep SQL in storage and decisions in their owner |

Composition is limited to console_asgi, service_app and operations_console_app
at the src root. Other internal module paths use underscore- or dot-separated
tokens. Storage tokens are postgres, store, repository and storage. Presentation
tokens are ui, routes, presentation, app, page and api. Storage takes precedence.
The checker also recognizes the web frameworks and DB drivers listed in
`layer()`. Outside storage it flags execute, executemany and executescript
with a literal or f-string first argument as potential direct SQL.

The shared AST import reader includes local and relative imports, typing
branches and recognized literal dynamic imports. Internal targets must
resolve to Python files. An import counts once per target and source line.
A forbidden edge is tied to the caller file, qualified scope, rule and target.
Moving it to another function or file consumes no credit from its old location.
Size and breadth budgets are numeric per file. Once a reduction merges the
next comparison uses that lower ceiling, down to the normal limit.

CI reads the checker and helpers from the PR base, with a first-install
fallback for the new checker. It derives exceptions from base sources, with
no editable inventory. Review workflow and policy edits separately. The
independent cycle check stays in the PR handoff job. Static classification
cannot establish semantic ownership, see arbitrary dynamic dispatch, or
distinguish every non-SQL execute method. Review these cases explicitly.

### Private module references (MET-346)

The same module check counts imports of single-underscore names and attribute
access through imported modules under `src`. Use `--list` for line numbers and
totals by caller domain. Each occurrence counts, including unused imports.
An allowance belongs to the calling file, named scope, target module and
private name in the exact PR base. Deleting the reference removes that
allowance once merged. Local helpers and public imports with a private alias
are fine.

Review dynamic lookups, re-exports and rebinding by hand. The checker follows
static import aliases and parameter shadowing without tracing runtime values
or resolving competing bindings on different control paths.

## Production console ownership (MET-295)

Run `python -I scripts/check_console_ownership.py --base origin/main` from the
repository root with the development dependencies installed. Use `--snapshot`
alone for every method and its defining classes in Python lookup order. The
first class owns dispatch. The remaining classes may supply explicit delegates
or compatibility entry points. Python does not automatically invoke them all.

The two classes selected by `src/console_asgi.py` were measured after the MET-299 workflow startup change.
Depth excludes `object`. A name counts once when at least two classes define it.

| Console | Depth | Overlapping function names | Including method descriptors | Constructors |
| --- | ---: | ---: | ---: | ---: |
| Azure | 14 | 25 | 27 | 5 |
| Durable | 13 | 24 | 26 | 5 |

The function count uses `inspect.isfunction` on each class dictionary for
comparison with the audit. CI also includes static, class and partial methods.
This captures the mixed definitions of `_public_account` and
`repair_kind_for_submission`. At the [MET-299 baseline](../change-contracts/met299-console-beslisvolgorde.md)
four classes defined `review_object` and three defined `correct_object`. Each now has one production entry.
The former direct probes in `test_closed_review_loop_v1.py` and `test_ko_single_way.py`
now exercise the follow-up and decision steps with no repair authority.

The [fourth MET-299 assessment](../change-contracts/met299-evaluatie.md) records the remaining work.
Only the two complete production classes declare PostgreSQL authority. The Review adapter
requires the audit store. Documents checks the shared Review database before the four
workflow schema checks. ASGI constructs the stores, while the console validates them
once, including for direct construction. Canonical publication keeps its own check.

### Decision paths

| Entry point | Effective owner and control order |
| --- | --- |
| `ingest` document intake | `src/ingest/document_intake_v1.py` checks the role, selects receipt or processing and validates the input fields. A decision tree always waits for explicit annotation. The console supplies the storage and processing adapters. The PostgreSQL document store checks prior registration for operational retries. |
| `ingest` source validation | `src/ingest/source_validation_v1.py` normalizes filenames and checks source types after review selection and before registration. It calls the configured URL fetcher from `ingest_limits_v1` and the existing decision-tree freeze checks. It also validates the version and normalizes the source date. Document intake computes the digest before registration. |
| `ingest` document registration | `src/ingest/document_registration_v1.py` owns command identity, replay and receipt. The console supplies the transaction boundary, successor guard and verified source storage. Receipt alone never starts processing. See `tests/test_ingest_registration.py` for rollback and lost acknowledgement on both consoles. |
| Direct upload, first processing attempt | `src/vorming/source_selection_v1.py` reserves bounded work after receipt. `src/vorming/reextraction_v1.py` rechecks the active attempt, deadline, revision, role and source before activation. Receipt alone bypasses this operation. See `tests/test_initial_formation.py` and `tests/test_bounded_processing_lifecycle.py`. |
| Processing status and page accounting | `src/vorming/processing_status_v1.py` derives retry and resume decisions for the document view using the injected task store. `src/vorming/source_accounting_v1.py` authorizes and records a page explanation within the existing reprocessing transaction. See `tests/test_page_accounting.py` and `tests/test_docling_contract_v1.py`. |
| Work queues and selection | `src/workflows/task_counts_v1.py` limits counts by role for both object and PostgreSQL projections. `src/documents/document_selection_v1.py` resolves documents and matches family and class. `src/review/question_selection_v1.py::select_for_question` applies approval and passage eligibility before returning results. See `tests/test_queue_selection.py` and `tests/test_console_badge_counts_postgres_v1.py`. |
| Review source passages | `src/review/source_passages_v1.py` opens the original via the existing verified byte reader and shares a PDF handle only within a batch. `src/review/source_views_v1.py` resolves stored fragments, candidate evidence and explicit view preparation. Explicit preparation calls `src/workflows/formation_task_store_v1.py::FormationTaskStore.pin_review_source` within the checked document transaction. See `tests/test_review_source_pinning.py`, `tests/test_review_source_records_v1.py` and `tests/test_review_source_http_v1.py`. |
| Object type confirmation | `src/review/object_type_confirmation_v1.py` checks assignment, eligibility and source access. It prepares the revision and invalidates the affected bindings through the existing Review transition and store. See `tests/test_object_type_and_families.py` and `tests/test_t11_knowledge_revision_lineage.py`. |
| Document families | `src/documents/document_families_v1.py` resolves the first stored spelling via topic identity, groups cards and moves a document under the write lock without changing its objects. See `tests/test_object_type_and_families.py` and `tests/test_operations_console_mvp.py`. |
| Document class change | `src/documents/klasse_wijzigen_v1.py` owns the reviewer check, same-model restriction, full re-review and class change audit. The workflow store commits objects, bindings, envelope and event together. See `tests/test_document_class_change.py` and `tests/test_v226_klasse_wijzigen.py`. |
| Literal sentence continuation | `src/review/source_continuation_v1.py` checks the assigned reviewer, adjacent literal text and source spans via the existing materialiser. The production repair console owns the atomic revision check. The existing `correct_object` writes one revision for object-scoped review. See `tests/test_source_bound_continuation_repair.py`. |
| Unpublished deletion | `src/ingest/unpublished_deletion_v1.py` checks uploader or publisher access, publication and title, records deletion and protects shared source bytes. The workflow document adapter owns the independent transaction. Cleanup follows commit. See `tests/test_unpublished_deletion.py`, `tests/test_v220_unpublished_document_delete.py` and `tests/test_g2_azure_blob_adapter.py`. |
| Formation recovery | `src/vorming/formation_recovery_commands_v1.py` checks resume eligibility, reserves retries and resumes, and grants publisher recovery. It uses `processing_retry_v1` for attempt identity, expiry, limits and grant consumption. Fresh work runs after commit. See `tests/test_resv1_reservation_configuration.py`, `tests/test_processing_authorization.py` and `tests/test_processing_retry_postgres.py`. |
| Unpublished source re-extraction | `src/vorming/reextraction_v1.py` authorizes re-extraction and checks the source, revision, claim and configuration again at activation. Resume and re-extraction share the human review guard. The console supplies the storage adapters. See `tests/test_a3_attempt_correctness.py`, `tests/test_708_reprocessing_guard_postgres.py` and `tests/test_resv1_reservation_configuration.py`. |
| Frozen source to review objects | `src/vorming/source_objects_v1.py` shares the canonical manifest, deterministic transformation, Admission or tree flags, passage registration and policy projection between initial processing and re-extraction. Candidate creation stays with materialisation. |
| `ingest` review choice | `src/review/ingest_review_v1.py` resolves the ordered reviewers, policy and configuration before fetching the source. It uses the existing configuration and policy rules. Account checks stay with the identity adapter and console. Document registration owns command hashing and receipt replay. Intake prevents a replay from starting another processing attempt. |
| `confirm_relations` | `src/review/relation_confirmation_v1.py` checks the assigned reviewer and prepares relation revisions and invalidations. Direct confirmation and support repair use the console entry and the existing workflow commit. First review calls only the preparation function and commits with its review decision. |
| `correct_object` | `ReviewClosureConsole` checks the review store. `src/review/object_correction_v1.py::correct_source_bound_object` checks mutability, suppresses the legacy automatic proposal and validates source text. Constructed units use kernel validation. `OperationsConsole._correct_object_revision` binds the revision writer in the same module. |
| `review_object` | `ReviewClosureConsole` checks storage and selects the command context. `src/review/first_review_v1.py::apply_review_submission` checks mutability, runs the repair gate and only then invokes follow-up. The gate can stop the command but cannot dispatch a decision. Follow-up calls `apply_review_decision` and appends the required audit evidence in the same mutation scope. Only structured resolution can pass an authorised repair directly to follow-up. |
| `submit_review_resolution` | `ReviewClosureConsole` checks the store, chooses the command scope and checks mutability before explicitly invoking `DeterministicRepairReviewConsole` for repair validation. |
| `approve_second_review` and `reject_second_review` | Both consoles expose `src/review/second_review_v1.py` directly through `OperationsConsole`. Inside `atomic_snapshot_mutation`, Review checks the assigned independent reviewer, revision, policy and current approvals. Only approval supports decision trees. The KO transition, bindings and ledger share the existing write transaction. First and second decisions use `review_authorization_v1` for interaction identity and approval recording. Rollback and restart proof in `tests/test_second_review_reject_1064.py`. |
| `batch_review_normal_risk` | `ClosedLoopReviewConsole` selects the atomic command or mutation scope. `ProportionateReviewConsole` checks reviewer assignment, revision and member eligibility before individual decisions. |
| `consider_publish` | `PublicationReadinessMixin` checks the publisher role and reads current inputs. `ClosedLoopReviewConsole.technical_publication_readiness` adds disposition conflicts to the base projection from `src/publication/technical_readiness_v1.py`. Review duties and source accountability feed the verdict. Lower consoles inherit the authorized `OperationsConsole.consider_publish` entry, which uses the same total projection without requiring the mixin in their MRO. The direct entry and both production compositions are exercised in `tests/test_t12_publication_readiness_authority.py`. |
| `publish` | `OperationsConsole.publish` delegates to `src/publication/document_publication_v1.py`. It checks the role, locks the workflow document, reloads the selection and verifies the same tree confirmation used by the UI. `DurablePublicationConsole._publish_locked` reconciles existing releases and checks readiness before a new release. During publication-state validation Azure overrides the Durable source hook to read back active sources. |

First review validates the original choices before preparing a detached object
in `first_review_preparation_v1`. A revision consumes the repair permission for
that exact object before `review_workflow_v3` applies the decision. The KO
transition verifies the resulting state. `first_review_audit_v1` prepares the
event for the same commit as the history and authorizations. Deferral returns
through its existing separate path. Follow-up and repair evidence remain in
the enclosing command. See `tests/test_pg_command_review_evidence.py` and
`tests/test_ko_transitions_postgres.py` for rollback and restart evidence.

The separate transaction, policy and persistence checks explain why some
overrides remain. A shorter chain is safe only when its required checks still
run. The preflight compares both consoles independently against the PR base.
It rejects deeper chains, new or reordered overlaps and changes to the first
owner of a critical method, including a move between two single owners.
Removing redundant lower definitions is allowed. A deliberate critical
handover requires a separately reviewed change to the base policy first.
Behavioral tests remain necessary for changes inside method bodies.

### Object corrections (MET-272)

Both production consoles and source continuation use the same keyword-only
`ReviewClosureConsole.correct_object` entry. The closed-loop layer binds the
source checks to Review functions. Structured repairs and merges already bind
their evidence and call `_correct_object_revision` directly. The direct probes
in `test_a09_source_repair.py` and `test_ko_single_way.py` exercise that writer
without a second public entry. The production probes in
`test_console_decision_order.py` check that unbound text never reaches it.

* `review/object_correction_v1.py` checks the actor, assignment, scope,
  publication state and expected revision. It owns the write decision.
* `review/correction_preparation_v1.py` prepares a successor using the existing
  revision, materialisation, evidence and admission rules. Preparation writes
  neither object history nor audit records.
* Under the existing write lock and reprocessing transaction, Review reloads
  the state and checks source, revision, mutability, applicable fragments and
  actor permissions again. The existing store commits history, any envelope
  update, invalidated bindings and the two audit events together. A stale
  caller must reload. A failed write uses the existing recovery path.
