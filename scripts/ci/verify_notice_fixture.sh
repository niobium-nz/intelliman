#!/usr/bin/env bash
# Reproduce the exact historical, no-Azure hosted-notice fixture and model.
# Intended for the hosted fixture-proof workflow, not the normal operator path.
set -euo pipefail
umask 077
root="$(git rev-parse --show-toplevel)"
source="$(realpath "${1:?exact fixture source checkout}")"
output="$(realpath "${2:?private output directory}")"
real_clock="${3:-false}"
pin=877519124673b841866806610d5dc0b76f76b5df
source_tree=16912be3b1a053adc451a7fbd80ba29ed6c42787
fixture="$root/scripts/direct/notice-hosted-fixture"
pinned="$source/scripts/direct/notice-hosted-fixture"
[[ "$real_clock" == true || "$real_clock" == false ]]
test "$(git -C "$source" rev-parse HEAD)" = "$pin"
test "$(git -C "$source" rev-parse 'HEAD^{tree}')" = "$source_tree"
# The native model fetches this historical reviewed fixture, not current main.
# Refuse to silently exercise changed harness bytes against that stale pin.
for name in restore-build.sh job-start.sh NoticeFixture.csproj Program.cs FixtureManifest.cs \
  RealRun.cs OfflineWire.cs packages.sha256 sources.sha256; do
    cmp -s "$fixture/$name" "$pinned/$name"
done
test "$(dotnet --version)" = 10.0.405
test -d "$output" && test "$(find "$output" -mindepth 1 -maxdepth 1 | wc -l)" = 0
work="$(mktemp -d "${RUNNER_TEMP:?}/intelliman-notice-fixture.XXXXXX")"
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/feed"
# Only the exact public raw package hashes listed by the pinned fixture are
# downloaded. The restore itself uses the sole verified local flat feed.
while read -r sha path; do
  [[ "$sha" =~ ^[0-9a-f]{64}$ && "$path" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]]
  file="${path##*/}"
  test ! -e "$work/feed/$file"
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    --connect-timeout 10 --max-time 30 "https://api.nuget.org/v3-flatcontainer/${path#./}" -o "$work/feed/$file"
  (cd "$work/feed"; printf '%s  %s\n' "$sha" "$file" | sha256sum --check --strict --status)
done < "$fixture/packages.sha256"
bash "$fixture/restore-build.sh" "$work" "$source" "$fixture"
if [[ "$real_clock" == true ]]; then
  dotnet "$work/offline/NoticeFixture.dll" --self-test-real-clock
fi

compiler="$work/bicep"
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
  --connect-timeout 10 --max-time 60 https://github.com/Azure/bicep/releases/download/v0.49.2/bicep-linux-x64 -o "$compiler"
printf '%s  %s\n' '0ab9de90c2493f206f8281bae74f9ee2d5ed3605548dab1adf41fef185e1f7c5' "$compiler" \
  | sha256sum --check --strict --status
chmod +x "$compiler"
"$compiler" build "$fixture/job.bicep" --no-restore --outfile "$output/compiled-arm.json"
python3 -B -E -s "$fixture/verify-job.py" "$output/compiled-arm.json"
arm_sha="$(sha256sum "$output/compiled-arm.json" | cut -d' ' -f1)"
[[ "$arm_sha" =~ ^[a-f0-9]{64}$ ]]
jq -n --arg source "$pin" --arg tree "$source_tree" --arg fixture "$(git -C "$root" rev-parse HEAD)" \
    --arg digest "$arm_sha" --argjson realClock "$real_clock" \
  '{scenario:"notice-hosted",pinnedSource:$source,pinnedSourceTree:$tree,workflowSource:$fixture,
    compiledArmSha256:$digest,verifiedPublicPackages:34,offlineHostedLoop:true,realClockOffline:$realClock,
    modelFourCreateOnly:true,nativeAzureExecution:false,providerCalls:false}' > "$output/fixture-proof.json"
echo 'PASS - preserved source/SDK fixture and exact four-create model; no Azure or provider execution.'
