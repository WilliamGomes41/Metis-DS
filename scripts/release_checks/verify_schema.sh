#!/usr/bin/env bash
# Run from the release checkout using the operator's libpq credentials.
set -euo pipefail
release_sha=${1:?Pass the full release commit SHA}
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
checksum=13b71d49dfd72719492cc5dd85a7394083bfc3da7c505d247f7121bbf1800879
printf '%s  %s\n' "$checksum" "$work/check.sql" | sha256sum -c -
psql -X -wqAt -v ON_ERROR_STOP=1 -f "$work/check.sql" > "$work/result"
awk -F '|' '
    { print }
    NF != 6 || ("nr" $1) != sprintf("nr%03d", NR) || $3 !~ /^[1-9][0-9]*$/ ||
        $4 != "0" || $5 != "KOMT OVEREEN" || $6 != "0" { failed=1 }
    END { if (failed || NR != 47) exit 1 }
' "$work/result"
printf 'schema_verified commit=%s database=metis migrations=47 differences=0 sha256=%s\n' "$release_sha" "$checksum"
