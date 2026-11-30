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
export PGDATABASE=metis PGCONNECT_TIMEOUT=10 PGOPTIONS='-c default_transaction_read_only=on'
if [[ $(git rev-parse HEAD) != "$release_sha" ||
      $(git rev-parse HEAD:db/migrations) != c38398664423cbbc33d7feca9b881c2074a8c292 ||
      $(git rev-parse HEAD:db/schema_v2.sql) != ef9cff973709767e090e889d7f0eb2c704499d37 ]]; then
    echo 'STOP: checkout or schema inputs differ from the verified reference' >&2
    exit 1
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git show HEAD:scripts/release_checks/schema.sql > "$work/check.sql"
checksum=df5d0a2684f1b777f5d40ad194ec33ad2b68f2851496f48d5b30a1946f7771cc
printf '%s  %s\n' "$checksum" "$work/check.sql" | sha256sum -c -
psql -X -wqAt -v card_mode="$card_mode" -v ON_ERROR_STOP=1 -f "$work/check.sql" > "$work/result"
awk -F '|' -v mode="$card_mode" '
    { print }
    mode == "legacy" && NR == 28 && $0 == "027|review_card_facts|0|0|OPTIONEEL AFWEZIG|0" { next }
    NF != 6 || ("nr" $1) != sprintf("nr%03d", NR-1) || $3 !~ /^[1-9][0-9]*$/ ||
        $4 != "0" || $5 != "KOMT OVEREEN" || $6 != "0" { failed=1 }
    END { if (failed || NR != 48) exit 1 }
' "$work/result"
printf 'schema_verified commit=%s database=metis migration_rows=47 differences=0 sha256=%s\n' "$release_sha" "$checksum"
