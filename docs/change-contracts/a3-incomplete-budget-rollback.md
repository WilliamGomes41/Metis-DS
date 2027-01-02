# #628 rewrite risk HIGH: rollback plan for the durable 'incomplete_budget' state

Rewrite risk: high (reclassified after Sherlock retro-audit / Codex). This document is the rollback plan; it changes no code.

## What is durable
- `processing_attempts[].state = 'incomplete_budget'` (new value), `phase = 'budget_stopped'`, `stop_reason`, `semantic_contract_version`, `reserved_semantic_contract_version`, `processing_configuration` on attempts.
- No backfill: existing 'succeeded' attempts were NOT rewritten.

## Readers that MOETEN understand the state
status/retry cap (processing_retry_v1), source_selection_v1 (Hervatten/onderbroken), source_selection_ui_v1, blockage_diagnostics_v1, processing_trace_v1, duplicate-command receipts (operations_console_v1 `{"succeeded","incomplete_budget"}`).

## Rollback rules

Use a target that supports 1/1 storage and preserves `incomplete_budget`.
Never rewrite attempt history to make a precheck pass.

1. Set `METIS_PROCESSING_ADMISSION=closed` on all instances and restart them.
   This closes new reservations only. Stop the console if all writes must stop.
2. Drain existing work. Wait for expired attempts to be marked interrupted.
3. Run `python scripts/processing_rollback_precheck.py --postgres` with read access
   to the workflow database. Exit 2 blocks rollback for stored `running` or
   `incomplete_budget` attempts. Exit 1 signals unreadable or incomplete input.
   Exit 0 clears only the attempt check. It cannot certify target compatibility.
   Local envelopes cannot establish the state of PostgreSQL.
4. Keep admission closed through deployment. Reopening it invalidates the result.
