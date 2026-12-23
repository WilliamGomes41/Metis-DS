#!/usr/bin/env bash
set -euo pipefail
p=$(cd "$(dirname "$0")" && pwd)
test "$(git rev-parse HEAD)" = c56aac4e2b433c2cf2c440b7dc004a0f6b3a5c1d
(cd "$p" && sha256sum -c plan.sha256)
unset GH_TOKEN GITHUB_TOKEN LINEAR_API_KEY Nox OPENAI_API_KEY
export METIS_BROWSER_EXECUTABLE=/usr/bin/chromium
export METIS_PLAYWRIGHT_MODULE=$(node -p "require.resolve('playwright')")
export TMPDIR=$(mktemp -d)
echo "Uitvoer in $TMPDIR"
mkdir -p "$TMPDIR/tests/nox_pilot"
cp "$p/../test_nox_pilot.py" "$TMPDIR/tests/"
touch "$TMPDIR/tests/__init__.py"
cp "$p"/{fixture361.py,pilot.cjs,plan.json,plan.sha256,run.sh,decision.py,controls.py} "$TMPDIR/tests/nox_pilot/"
p="$TMPDIR/tests/nox_pilot"
bash scripts/test_postgres.sh >/dev/null
python -m pytest -q tests/test_nox_shell.py::test_help_only_on_request tests/test_nox_commands.py::test_no_model tests/test_nox_annotate.py::test_once tests/test_nox_annotate.py::test_help_only_on_request tests/test_nox_source_selection.py::test_isolation tests/test_nox_transcription.py::test_failure_does_not_echo_provider_content tests/test_guideline_selection_overview.py::test_read_type_specific_fields_and_shared_context tests/test_guideline_selection_overview.py::test_protect_bound_cards_and_read_only_access tests/test_annotation_sharing_postgres.py::test_share_rolls_back_after_actual_second_write_and_replays_once tests/test_annotation_sharing_postgres.py::test_directed_reuse_respects_all_three_questions_through_build --junitxml="$TMPDIR/checks.xml"
python "$p/controls.py" "$TMPDIR/checks.xml"
bash "$p/run.sh"
cd "$TMPDIR"
python -m pytest -q tests/test_nox_pilot.py
python tests/nox_pilot/decision.py
