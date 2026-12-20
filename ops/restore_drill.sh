#!/usr/bin/env bash
# Restore the latest backup into a throwaway database, check it, and time it (issue #8).
#
#   BACKUP_DEST          where backup.sh wrote (s3://... or a directory)
#   AGE_IDENTITY_FILE    file holding the age private key (AGE-SECRET-KEY-...)
#   RESTORE_DATABASE_URL an EMPTY database to restore into (never production)
#   S3_ENDPOINT / AWS_*  for s3:// destinations
#   PG_RESTORE / PSQL    commands (defaults: pg_restore / psql)
#   BACKUP_FILE          optional: restore this file instead of the newest
set -euo pipefail
secs() { awk -v ms="$1" 'BEGIN { printf "%.1fs", ms / 1000 }'; }

: "${BACKUP_DEST:?}"; : "${AGE_IDENTITY_FILE:?}"; : "${RESTORE_DATABASE_URL:?}"
PG_RESTORE="${PG_RESTORE:-pg_restore}"
PSQL="${PSQL:-psql}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
t0=$(date +%s%3N)

# 1. Fetch
if [[ "$BACKUP_DEST" == s3://* ]]; then
  aws="aws --endpoint-url $S3_ENDPOINT"
  bucket="${BACKUP_DEST#s3://}"; bucket="${bucket%%/*}"
  prefix="${BACKUP_DEST#s3://$bucket}"; prefix="${prefix#/}"
  key="${BACKUP_FILE:-$($aws s3api list-objects-v2 --bucket "$bucket" --prefix "${prefix:+$prefix/}lexpro-" \
        --query 'sort_by(Contents[?ends_with(Key, `.dump.age`)], &LastModified)[-1].Key' --output text)}"
  [ -n "$key" ] && [ "$key" != "None" ] || { echo "No backups found in $BACKUP_DEST"; exit 1; }
  file="$(basename "$key")"
  $aws s3 cp "s3://$bucket/$key" "$work/$file" --only-show-errors
  $aws s3 cp "s3://$bucket/$key.json" "$work/$file.json" --only-show-errors || true
else
  file="${BACKUP_FILE:-$(ls -1 "$BACKUP_DEST"/lexpro-*.dump.age | sort | tail -1 | xargs basename)}"
  cp "$BACKUP_DEST/$file" "$work/"; cp "$BACKUP_DEST/$file.json" "$work/" 2>/dev/null || true
fi
t1=$(date +%s%3N)

# 2. Verify checksum, decrypt
if [ -f "$work/$file.json" ]; then
  want=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['sha256'])" "$work/$file.json")
  have=$(sha256sum "$work/$file" | cut -d' ' -f1)
  [ "$want" = "$have" ] || { echo "Checksum mismatch for $file"; exit 1; }
fi
age --decrypt --identity "$AGE_IDENTITY_FILE" --output "$work/db.dump" "$work/$file"
t2=$(date +%s%3N)

# 3. Restore into the empty target
$PG_RESTORE --no-owner --no-privileges --exit-on-error --dbname="$RESTORE_DATABASE_URL" "$work/db.dump"
t3=$(date +%s%3N)

# 4. Check what came back
q() { $PSQL "$RESTORE_DATABASE_URL" -AtXq -c "$1"; }
version=$(q "SELECT version_num FROM alembic_version")
counts=$(q "SELECT string_agg(t || '=' || n, ' ' ORDER BY t) FROM (
  SELECT 'tenants' t, count(*) n FROM tenants UNION ALL SELECT 'users', count(*) FROM users
  UNION ALL SELECT 'clients', count(*) FROM clients UNION ALL SELECT 'cases', count(*) FROM cases
  UNION ALL SELECT 'invoices', count(*) FROM invoices UNION ALL SELECT 'payments', count(*) FROM payments
  UNION ALL SELECT 'documents', count(*) FROM documents UNION ALL SELECT 'audit_events', count(*) FROM audit_events) x")
q "SELECT 1 FROM tenants LIMIT 1" >/dev/null
t4=$(date +%s%3N)

total=$((t4 - t0))
echo "Restored $file: schema $version; $counts"
echo "Timings: fetch $(secs $((t1-t0))), decrypt $(secs $((t2-t1))), restore $(secs $((t3-t2))), checks $(secs $((t4-t3))), total $(secs $total)"
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  { echo "### Restore drill: $(secs $total)"
    echo "Backup \`$file\` → schema \`$version\`"
    echo ""; echo "| fetch | decrypt | restore | checks | **total** |"; echo "|---|---|---|---|---|"
    echo "| $(secs $((t1-t0))) | $(secs $((t2-t1))) | $(secs $((t3-t2))) | $(secs $((t4-t3))) | **$(secs $total)** |"
    echo ""; echo "Rows: \`$counts\`"; } >> "$GITHUB_STEP_SUMMARY"
fi
