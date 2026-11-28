# Historical reports

These files are one-off step, audit and repair writeups from the 2026 pilot. They are not steering documents and not a fifth layer.

Current work is read in this order:

`PROTOCOL.md → acceptatietests → code`

The only current protocol is root `PROTOCOL.md` (v4.5.0). Technical documentation stays in `docs/`. New step, audit or repair writeups belong here, not at the repository root.

| Protocol archive | Contents |
|---|---|
| `protocol-v2/` | Frozen pre-v3 root documents and all individual V2 protocols; old paths are compatibility links only |
| `protocol-v3/` | Frozen v3 protocol and roadmap |
| `protocol-v4.0/` | Frozen v4.0 protocol and roadmap before v4.1 |
| `protocol-v4.1/` | Frozen v4.1 protocol and roadmap before v4.2 |
| `protocol-v4.2/` | Frozen v4.2 protocol and roadmap before v4.3 |
| [protocol-v4.3/](protocol-v4.3/PROTOCOL_BEFORE_ALIGNMENT_2026-11-01.md) | Byte-for-byte v4.3.0 protocol before the v4.3.1 alignment |
| [protocol-v4.3/PROTOCOL_v4.3.1.md](protocol-v4.3/PROTOCOL_v4.3.1.md) | Byte-for-byte v4.3.1 protocol before v4.4.0 (decision trees by human annotation) |
| [protocol-v4.4/PROTOCOL_v4.4.0.md](protocol-v4.4/PROTOCOL_v4.4.0.md) | Byte-for-byte v4.4.0 protocol before v4.5.0 (four eyes as advice; the uploader decides) |

The completeness assessment for the v4.1 consolidation is recorded in `PROTOCOL_V4_1_COMPLETENESS_2026-10-18.md`.

| File | Kind |
|---|---|
| `STEP2_README.md` | Step writeup |
| `STEP3_README.md` | Step writeup |
| `STEP4_README.md` | Step writeup |
| `STEP5_PREP_README.md` | Step writeup |
| `STEP5_CANONICAL_STORAGE_REPORT.md` | Step report |
| `STEP6_RETRIEVAL_ACCEPTANCE_PREP_REPORT.md` | Step report |
| `STEP7_LEXICAL_BASELINE_REPORT.md` | Step report |
| `STEP8_VECTOR_RETRIEVAL_REPORT.md` | Step report |
| `STEP9_HYBRID_AND_PROVIDER_REPORT.md` | Step report |
| `STEP10_LOCAL_INSPECTION_SERVICE_REPORT.md` | Step report |
| `STEP11_REVIEW_AND_HOLDOUT_REPORT.md` | Step report |
| `STEP12A_RETRIEVAL_SAFETY_REPORT.md` | Step report |
| `STEP12B_SOURCE2_ONBOARDING_REPORT.md` | Step report |
| `pre_step5_audit_2026-08-19.md` | Audit |
| `FULL_TECHNICAL_AUDIT_2026-08-19.md` | Audit |
| `REPOSITORY_BASELINE_REPORT.md` | Baseline report |
| `V2_MIGRATION_REPORT.md` | Migration report |
| `REPAIR45_REPORT.md` | Repair report |
| `INTEGRITY_REPAIR_SPRINT_REPORT.md` | Repair sprint report |
| `PRODUCT_API_V1_REPORT.md` | Product API report |
| [DEAD_CODE_REMOVAL.md](DEAD_CODE_REMOVAL.md) | Completed code-removal evidence, October 2026 |
| [WORKFLOW_POSTGRES_READINESS.md](WORKFLOW_POSTGRES_READINESS.md) | Historical step-8 migration readiness, September 2026 |
| [availability-repair-report.md](availability-repair-report.md) | Initial availability repair; later verification remains in the linked follow-up |
| [context-preservation-verification.md](context-preservation-verification.md) | Dated implementation and verification report |
| [SOURCE_CONTEXT_ADVERSARIAL_REVIEW.md](SOURCE_CONTEXT_ADVERSARIAL_REVIEW.md) | Historical source-context review evidence |
| [ROUTE_COMPARISON.md](ROUTE_COMPARISON.md) | Retired route-comparison contract; recorded legacy comparisons remain readable |

Protocol v3 is bevroren in `protocol-v3/`. De classificatie van oude bestanden en nog actieve operatorpaden staat in `LEGACY_CLASSIFICATION_2026-09-27.md`.

De voormalige Step 10-fixturebouwer en het bijbehorende handmatige smoke-script zijn als niet-uitvoerbare tekst bewaard in `step10-code/`. Hun oorspronkelijke actieve paden zijn verwijderd nadat runtime-, test- en buildaanroepen waren gecontroleerd.
