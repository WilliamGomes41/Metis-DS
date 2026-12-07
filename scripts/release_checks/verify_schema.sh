#!/usr/bin/env bash
# Run from the release checkout using the operator's libpq credentials.
set -euo pipefail
release_sha=${1:?Pass the full release commit SHA}
card_mode=${2:?Pass the verified production review-card mode (legacy or compact)}
case "$card_mode" in
    legacy|compact) ;;
    *) echo "STOP: unknown review-card mode" >&2; exit 1 ;;
esac
: "${PGHOST:?Set PGHOST to the verified production PostgreSQL host}"
: "${PGUSER:?Set PGUSER to the read-only verification identity}"
export PGSSLMODE=verify-full
if [[ -z ${PGSSLROOTCERT:-} ]]; then
    PGSSLROOTCERT=$(python3 -c 'import ssl; print(ssl.get_default_verify_paths().cafile or "")')
fi
if [[ ! -f "$PGSSLROOTCERT" || ! -r "$PGSSLROOTCERT" ]]; then
    echo 'STOP: PostgreSQL trust root unavailable' >&2
    exit 1
fi
export PGSSLROOTCERT
export PGDATABASE=metis PGCONNECT_TIMEOUT=10 PGOPTIONS='-c default_transaction_read_only=on'
if [[ $(git rev-parse HEAD) != "$release_sha" ||
      $(git rev-parse HEAD:db/migrations) != 8c6b7fc6dab5cf8fe4141e84da037480b0f1ef1d ||
      $(git rev-parse HEAD:db/schema_v2.sql) != ef9cff973709767e090e889d7f0eb2c704499d37 ]]; then
    echo 'STOP: checkout or schema inputs differ from the verified reference' >&2
    exit 1
fi
expected_collation=${3:?Pass the database collation digest from the release reference}
if [[ ! "$expected_collation" =~ ^[0-9a-f]{32}$ ]]; then
    echo 'STOP: invalid reference database collation digest' >&2
    exit 1
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git show HEAD:scripts/release_checks/database_collation.sql > "$work/locale.sql"
actual_collation=$(psql -X -wqAt -v ON_ERROR_STOP=1 -f "$work/locale.sql")
if [[ "$expected_collation" != "$actual_collation" ]]; then
    echo 'STOP: database collation differs from release reference' >&2
    exit 1
fi
git show HEAD:scripts/release_checks/schema.sql > "$work/check.sql"
checksum=230488d96ea419fe367e90af83f7019a799b6fe696bdf505a3a1e1433beb5f2c
printf '%s  %s\n' "$checksum" "$work/check.sql" | sha256sum -c -
psql -X -wqAt -v card_mode="$card_mode" -v ON_ERROR_STOP=1 -f "$work/check.sql" > "$work/result"
awk -F '|' -v mode="$card_mode" '
    { print }
    mode == "legacy" && NR == 28 && $0 == "027|review_card_facts|0|0|OPTIONEEL AFWEZIG|0" { next }
    NF != 6 || ("nr" $1) != sprintf("nr%03d", NR-1) || $3 !~ /^[1-9][0-9]*$/ ||
        $4 != "0" || $5 != "KOMT OVEREEN" || $6 != "0" { failed=1 }
    END { if (failed || NR != 50) exit 1 }
' "$work/result"
printf 'schema_verified commit=%s database=metis migration_rows=49 differences=0 sha256=%s\n' "$release_sha" "$checksum"
