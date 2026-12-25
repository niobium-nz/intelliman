#!/usr/bin/env bash
# Shared exact source/release and compiler setup; no Azure/route read.
set -euo pipefail
umask 077
test "$GITHUB_REPOSITORY" = niobium-nz/intelliman
test "$GITHUB_REF" = refs/heads/main
test "$GITHUB_REF_PROTECTED" = true
test "$GITHUB_RUN_ATTEMPT" = 1
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
test "$(gh api "repos/$GITHUB_REPOSITORY/git/ref/heads/main" --jq .object.sha)" = "$GITHUB_SHA"
[[ "$PREPARED_REVISION" =~ ^r-[a-f0-9]{64}$ ]]
bash scripts/ci/check_release.sh catalog
compiler="$RUNNER_TEMP/intelliman-prepared-bicep"
curl --fail --silent --show-error --location --retry 2 --max-time 120 \
    https://github.com/Azure/bicep/releases/download/v0.49.2/bicep-linux-x64 --output "$compiler"
echo "0ab9de90c2493f206f8281bae74f9ee2d5ed3605548dab1adf41fef185e1f7c5  $compiler" | sha256sum --check
chmod 700 "$compiler"
printf 'PINNED_BICEP=%s\n' "$compiler" >> "$GITHUB_ENV"
