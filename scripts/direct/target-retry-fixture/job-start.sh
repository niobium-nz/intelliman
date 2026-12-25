#!/usr/bin/env bash
# Only for a separately authorized isolated one-shot ACA fixture job.
set -Eeuo pipefail
umask 077
stage=arguments
progress(){ stage="$1"; printf 'BOOT retry-fixture stage=%s\n' "$stage"; }
failed(){ rc=$?; printf 'FAIL bootstrap stage=%s rc=%s\n' "$stage" "$rc" >&2; exit "$rc"; }
trap failed ERR
progress arguments
rev="${1:?exact fixture revision}"; account="${2:?fixture TEST storage account}"; nonce="${3:?nonce}"; client="${4:?fixture UAMI client ID}"
[[ "$account" == intellimanstdtest && "$rev" =~ ^[0-9a-f]{40}$ && "$nonce" =~ ^[0-9a-f]{16}$ && "$client" =~ ^[0-9a-fA-F-]{36}$ ]]
progress sdk
test "$(uname -m)" = x86_64; test "$(dotnet --version)" = 10.0.405
progress identity-readiness
test -n "${IDENTITY_ENDPOINT:-}"
test -n "${IDENTITY_HEADER:-}"
progress work-directory
work=/tmp/im116r;test ! -e "$work";mkdir -m700 "$work";trap 'rm -rf -- "$work"' EXIT
mkdir "$work/feed" "$work/git-home"
export HOME="$work/git-home" GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 DOTNET_CLI_TELEMETRY_OPTOUT=1
unset AZURE_CLIENT_SECRET AZURE_FEDERATED_TOKEN_FILE AZURE_CLIENT_CERTIFICATE_PATH
# Public immutable source and public package bytes only. No ambient git credentials.
progress public-source-fetch
git init -q "$work/app"
git -C "$work/app" -c credential.helper= -c http.followRedirects=false fetch --quiet --no-tags --depth=1 https://github.com/niobium-nz/intelliman.git "$rev"
progress exact-source-checkout
test "$(git -C "$work/app" rev-parse FETCH_HEAD)" = "$rev"
git -C "$work/app" remote add origin https://github.com/niobium-nz/intelliman.git
git -C "$work/app" checkout --quiet --detach "$rev"
fixture="$work/app/scripts/direct/target-retry-fixture"
progress public-raw-feed
# This exact immutable helper permits one total retry for a transient public
# transport error; it never retries a hash/signature/protocol failure.
bash "$fixture/public-feed.sh" "$work/feed" "$fixture/packages.sha256"
progress locked-bootstrap
bash "$fixture/restore-build.sh" "$work" "$work/app"
# Four-minute execution + ten-second teardown reservation inside 600s outer cap.
progress execution-deadline
(( SECONDS <= 350 ))
progress actual-execution
dotnet "$work/real/Intelliman.Server.Tests.dll" --execute "$account" "$nonce" "$client"
