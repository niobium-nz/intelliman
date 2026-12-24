#!/usr/bin/env bash
# For a separately authorized one-shot ACA job only. No start/deployment action in this file.
set -euo pipefail
umask 077
rev="${1:?exact fixture revision}"; account="${2:?fixture storage account}"; nonce="${3:?nonce}"; client="${4:?fixture UAMI client ID}"
[[ "$account" == intellimanstdtest && "$rev" =~ ^[0-9a-f]{40}$ && "$account" =~ ^[a-z0-9]{3,24}$ && "$nonce" =~ ^[0-9a-f]{16}$ && "$client" =~ ^[0-9a-fA-F-]{36}$ ]]
test "$(uname -m)" = x86_64; test "$(dotnet --version)" = 10.0.405
test -n "${IDENTITY_ENDPOINT:-}" && test -n "${IDENTITY_HEADER:-}"
work=/tmp/im124h; test ! -e "$work"; mkdir -m700 "$work"; trap 'rm -rf -- "$work"' EXIT
mkdir "$work/feed" "$work/git-home"
export HOME="$work/git-home" GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 DOTNET_CLI_TELEMETRY_OPTOUT=1
unset AZURE_CLIENT_SECRET AZURE_FEDERATED_TOKEN_FILE AZURE_CLIENT_CERTIFICATE_PATH
# Public source only, no ambient Git or Azure credential. Exact revision and script are reviewed before launch.
git init -q "$work/app"
git -C "$work/app" -c credential.helper= -c http.followRedirects=false fetch --quiet --no-tags --depth=1 https://github.com/niobium-nz/intelliman.git "$rev"
test "$(git -C "$work/app" rev-parse FETCH_HEAD)" = "$rev"
git -C "$work/app" checkout --quiet --detach "$rev"
fixture="$work/app/scripts/direct/notice-hosted-fixture"
while read -r sha path; do
  [[ "$sha" =~ ^[0-9a-f]{64}$ && "$path" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]]
  file="${path##*/}"; test ! -e "$work/feed/$file"
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 30 "https://api.nuget.org/v3-flatcontainer/${path#./}" -o "$work/feed/$file"
  (cd "$work/feed"; printf '%s  %s\n' "$sha" "$file" | sha256sum --check --strict --status)
done < "$fixture/packages.sha256"
bash "$fixture/restore-build.sh" "$work" "$work/app" "$fixture"
# Reserve four-minute harness bound plus ten seconds for teardown; no retry.
(( SECONDS <= 290 ))
dotnet "$work/real/NoticeFixture.dll" --execute "$account" "$nonce" "$client"
