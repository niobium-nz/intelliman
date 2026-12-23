#!/usr/bin/env bash
# Build and test only a private TEST catalog variant; never rewrite the normal guard.
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
scratch=$(mktemp -d)
trap 'rm -f -- "$scratch/scripts/direct/guard.cjs" "$scratch/scripts/direct/test-guard.cjs" "$scratch/scripts/poc/sender-version.cjs"; rmdir "$scratch/scripts/direct" "$scratch/scripts/poc" "$scratch/scripts" "$scratch"' EXIT
mkdir -p "$scratch/scripts/direct" "$scratch/scripts/poc"
cp "$root/scripts/poc/sender-version.cjs" "$scratch/scripts/poc/sender-version.cjs"
for file in guard.cjs test-guard.cjs; do
    cp "$root/scripts/direct/$file" "$scratch/scripts/direct/$file"
done
git -C "$scratch" apply --no-index --check "$root/scripts/direct/legacy-catalog-guard.patch"
git -C "$scratch" apply --no-index "$root/scripts/direct/legacy-catalog-guard.patch"
node --check "$scratch/scripts/direct/guard.cjs"
node --test "$scratch/scripts/direct/test-guard.cjs"
