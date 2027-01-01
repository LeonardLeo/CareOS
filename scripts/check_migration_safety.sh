#!/usr/bin/env bash
# Fail closed if the migration comparison cannot be performed.
set -euo pipefail
base="${1:-}"
pathspec='services/api/alembic/versions/*.py'
if [[ ! "$base" =~ ^[0-9a-f]{40}$ ]] || [[ "$base" == "0000000000000000000000000000000000000000" ]]; then
  echo "::error::Missing or invalid migration comparison base."
  exit 1
fi
if ! git cat-file -e "$base^{commit}" 2>/dev/null; then
  git fetch --no-tags origin "$base"
fi
git rev-parse --verify "$base^{commit}" >/dev/null
deleted=$(git diff --name-only --diff-filter=D --no-renames "$base" HEAD -- "$pathspec")
if [[ -n "$deleted" ]]; then
  echo "::error::Migration files were deleted; manual migration-chain review required."
  printf '%s\n' "$deleted"
  exit 1
fi
changed=$(git diff --name-only --diff-filter=ACMRT --no-renames "$base" HEAD -- "$pathspec")
while IFS= read -r file; do
  [[ -n "$file" ]] || continue
  [[ -f "$file" ]] || { echo "::error::Missing migration file: $file"; exit 1; }
  if grep -qE '^\s*op\.(drop_table|drop_column)\(' "$file"; then
    if ! grep -q 'DESTRUCTIVE-MIGRATION-APPROVED' "$file"; then
      echo "::error file=$file::Destructive migration without sign-off."
      echo "Document data-loss assessment and obtain the required second approval."
      exit 1
    fi
  else
    status=$?
    if [[ "$status" != 1 ]]; then
      echo "::error::Migration inspection failed for $file"
      exit 1
    fi
  fi
done <<< "$changed"
echo "Migration comparison completed successfully against $base."
