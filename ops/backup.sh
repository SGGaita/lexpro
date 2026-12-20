#!/usr/bin/env bash
# Encrypted Postgres backup (issue #8).
#
#   BACKUP_DATABASE_URL  libpq URL of the database (use Neon's *unpooled* host)
#   AGE_RECIPIENT        age public key (age1...). Only the matching private key can decrypt.
#   BACKUP_DEST          s3://bucket/prefix (Cloudflare R2 via S3_ENDPOINT) or a local directory
#   S3_ENDPOINT          e.g. https://<account>.r2.cloudflarestorage.com   (s3:// only)
#   AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY                           (s3:// only)
#   RETENTION_DAYS       delete backups older than this (default 30)
#   PG_DUMP              pg_dump command (default: pg_dump; CI uses a Postgres 17 container)
set -euo pipefail
secs() { awk -v ms="$1" 'BEGIN { printf "%.1fs", ms / 1000 }'; }

: "${BACKUP_DATABASE_URL:?set BACKUP_DATABASE_URL}"
: "${AGE_RECIPIENT:?set AGE_RECIPIENT (age public key)}"
: "${BACKUP_DEST:?set BACKUP_DEST}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
PG_DUMP="${PG_DUMP:-pg_dump}"

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
name="lexpro-${stamp}.dump.age"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

started=$(date +%s%3N)
# Custom format: compressed, restorable table by table. Never written unencrypted to disk.
$PG_DUMP --format=custom --no-owner --no-privileges --dbname="$BACKUP_DATABASE_URL" \
  | age --encrypt --recipient "$AGE_RECIPIENT" > "$work/$name"
took=$(( $(date +%s%3N) - started ))

size=$(stat -c %s "$work/$name")
sha=$(sha256sum "$work/$name" | cut -d' ' -f1)
cat > "$work/$name.json" <<JSON
{"file": "$name", "created_utc": "$stamp", "bytes": $size, "sha256": "$sha", "dump_ms": $took,
 "format": "pg_dump custom, age-encrypted"}
JSON
[ "$size" -gt 1000 ] || { echo "Backup is suspiciously small ($size bytes)"; exit 1; }

if [[ "$BACKUP_DEST" == s3://* ]]; then
  : "${S3_ENDPOINT:?set S3_ENDPOINT for s3:// destinations}"
  aws="aws --endpoint-url $S3_ENDPOINT"
  $aws s3 cp "$work/$name" "$BACKUP_DEST/$name" --only-show-errors
  $aws s3 cp "$work/$name.json" "$BACKUP_DEST/$name.json" --only-show-errors
  cutoff=$(date -u -d "-${RETENTION_DAYS} days" +%Y%m%dT%H%M%SZ)
  bucket="${BACKUP_DEST#s3://}"; bucket="${bucket%%/*}"
  prefix="${BACKUP_DEST#s3://$bucket}"; prefix="${prefix#/}"
  for key in $($aws s3api list-objects-v2 --bucket "$bucket" --prefix "${prefix:+$prefix/}lexpro-" \
                --query 'Contents[].Key' --output text 2>/dev/null | tr '\t' '\n' | grep -v '^None$' || true); do
    ts=$(basename "$key" | sed -E 's/^lexpro-([0-9T]+Z).*/\1/')
    if [[ "$ts" < "$cutoff" ]]; then $aws s3 rm "s3://$bucket/$key" --only-show-errors; echo "Expired $key"; fi
  done
else
  mkdir -p "$BACKUP_DEST"
  cp "$work/$name" "$work/$name.json" "$BACKUP_DEST/"
  find "$BACKUP_DEST" -name 'lexpro-*' -mtime "+$RETENTION_DAYS" -delete
fi

echo "Backup $name: $size bytes in $(secs $took), sha256 $sha"
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  { echo "### Backup"; echo "| file | size | took | sha256 |"; echo "|---|---|---|---|";
    echo "| \`$name\` | $(numfmt --to=iec "$size") | $(secs $took) | \`${sha:0:16}…\` |"; } >> "$GITHUB_STEP_SUMMARY"
fi
