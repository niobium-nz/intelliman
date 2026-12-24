#!/usr/bin/env bash
# Starts only inside a separately authorized one-shot fixture job.
set -euo pipefail
mode="${6:?mode missing}"
window="${7:?UTC window missing}"
[[ "$mode" == --seed || "$mode" == --run ]]
[[ "$window" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:00:00Z$ ]]
window_epoch=$(date -u -d "$window" +%s)
now=$(date -u +%s)
if [[ "$mode" == --seed ]]; then
 (( now >= window_epoch - 2700 && now <= window_epoch - 300 ))
else
 if (( now < window_epoch )); then
  (( now >= window_epoch - 2700 ))
  printf '%s\n' 'Fixture initialization is inert before selected UTC window; no SDK/Dapr/token or data operation.'
  exec sleep 600
 fi
 (( now <= window_epoch + 180 ))
fi
umask 077
manifest="${1:?manifest missing}"
inventory="${2:?inventory missing}"
app="${3:?app revision missing}"
framework="${4:?framework revision missing}"
restore_build="${5:?restore/build helper missing}"
test "$app" = '5a442cf652ed6510fdeaaf47af30f8a9e2ddcd08'
test "$framework" = '91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4'
test "$(uname -m)" = x86_64
test -n "${IDENTITY_ENDPOINT:-}" && test -n "${IDENTITY_HEADER:-}"
test ! -e /tmp/im117
mkdir -m700 /tmp/im117
work=/tmp/im117
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/bin" "$work/feed" "$work/home"
export HOME="$work/home" DOTNET_CLI_HOME="$work/home" DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
export NUGET_PACKAGES="$work/packages" MSBUILDDISABLENODEREUSE=1 GIT_TERMINAL_PROMPT=0 GIT_CONFIG_NOSYSTEM=1
unset AZURE_CLIENT_SECRET AZURE_FEDERATED_TOKEN_FILE AZURE_CLIENT_CERTIFICATE_PATH
test "$(dotnet --version)" = 10.0.405
fetch() {
  local repo=$1 rev=$2 dest=$3
  git init -q "$dest"
  git -C "$dest" -c credential.helper= -c http.followRedirects=false fetch --quiet --no-tags --depth=1 "$repo" "$rev"
  test "$(git -C "$dest" rev-parse FETCH_HEAD)" = "$rev"
  git -C "$dest" -c advice.detachedHead=false checkout --quiet --detach "$rev"
}
fetch 'https://github.com/niobium-nz/intelliman.git' "$app" "$work/app"
fetch 'https://github.com/niobium-nz/Niobium.git' "$framework" "$work/framework"
# Preserve the same fixture compilation boundary as the offline build, outside the solution.
test -f "$work/app/scripts/direct/recovery-schedule-fixture/RecoveryScheduleFixture.csproj"
printf '%s' "$inventory" > "$work/package-inventory"
: > "$work/flat-inventory"
test "$(grep -c . "$work/package-inventory")" = 70
# Pre-download immutable public packages and check their actual raw nupkg hashes
# before restore can import any package targets. No fallback feed.
while read -r sha path; do
  test -n "$sha" || continue
  [[ "$sha" =~ ^[0-9a-f]{64}$ && "$path" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]]
  file="${path##*/}"
  test ! -e "$work/feed/$file"
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 30 \
    "https://api.nuget.org/v3-flatcontainer/${path#./}" -o "$work/feed/$file"
  (cd "$work/feed"; printf '%s  %s\n' "$sha" "$file" | sha256sum --check --strict --status)
  printf '%s  %s\n' "$sha" "$file" >> "$work/flat-inventory"
done < "$work/package-inventory"
(cd "$work/feed"; sha256sum --check --strict --status "$work/flat-inventory")
if [[ "$mode" == --run ]]; then
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 90 \
  https://github.com/dapr/dapr/releases/download/v1.19.3/daprd_linux_amd64-stablecomponents.tar.gz -o "$work/daprd.tar.gz"
echo "9ed36fcfae7af236d8a1a2903f53008cf88f50781669d72877882478e1feceb6  $work/daprd.tar.gz" | sha256sum --check --status
tar -xzf "$work/daprd.tar.gz" -C "$work/bin" daprd
echo "a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35  $work/bin/daprd" | sha256sum --check --status
chmod 700 "$work/bin/daprd"
fi
printf '%s' "$restore_build" > "$work/restore-build.sh"
bash "$work/restore-build.sh" "$work"
cd "$work/app/scripts/direct/recovery-schedule-fixture"
# Never echo the manifest or identity endpoint/header. The harness verifies both MI token tenant/principal.
printf '%s' "$manifest" > "$work/manifest.json"
# Leave the three-minute fixture budget and ten seconds for bounded cleanup.
(( SECONDS <= 250 ))
exec dotnet bin/Release/net10.0/RecoveryScheduleFixture.dll "$mode" "$work/manifest.json"
