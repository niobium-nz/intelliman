#!/usr/bin/env bash
# Only start inside the separately controlled one-shot disposable Azure job.
set -euo pipefail
umask 077
runnerRev="${1:?runner revision}"; runnerTree="${2:?runner tree}"; packageHash="${3:?package receipt hash}"
lockHash="${4:?locks receipt hash}"; buildHash="${5:?restore script hash}"; downloadHash="${6:?downloader receipt hash}"
account="${7:?fixture account}"; nonce="${8:?nonce}"; client="${9:?exact UAMI client GUID}"
[[ "$runnerRev" =~ ^[0-9a-f]{40}$ && "$runnerTree" =~ ^[0-9a-f]{40}$ && "$packageHash" =~ ^[0-9a-f]{64}$ && "$lockHash" =~ ^[0-9a-f]{64}$ && "$buildHash" =~ ^[0-9a-f]{64}$ && "$downloadHash" =~ ^[0-9a-f]{64}$ ]]
[[ "$nonce" =~ ^[0-9a-f]{16}$ && "$account" == "imdashfx$nonce" && "$client" =~ ^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$ && "$client" != 00000000-0000-0000-0000-000000000000 ]]
test "$(uname -m)" = x86_64
test "$(dotnet --version)" = 10.0.405
[[ -n "${IDENTITY_ENDPOINT:-}" && -n "${IDENTITY_HEADER:-}" ]]
work=$(mktemp -d /tmp/imdashfx-run.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
mkdir -m700 "$work/feed" "$work/git-home"
export HOME="$work/git-home" GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 DOTNET_CLI_TELEMETRY_OPTOUT=1
unset AZURE_CLIENT_SECRET AZURE_FEDERATED_TOKEN_FILE AZURE_CLIENT_CERTIFICATE_PATH
unset GIT_ASKPASS SSH_ASKPASS GIT_SSH_COMMAND GIT_PROXY_COMMAND GIT_CONFIG_COUNT GIT_CONFIG_GLOBAL GIT_CONFIG_SYSTEM GIT_CONFIG_PARAMETERS GIT_DIR GIT_WORK_TREE
# Exact public source, no ambient Git credential or private artifact access.
fetch_exact() {
    local directory="$1" repository="$2" revision="$3" tree="$4"
    git init -q "$directory"
    git -C "$directory" remote add origin "https://github.com/niobium-nz/$repository.git"
    timeout --kill-after=5s 85s git -C "$directory" -c credential.helper= -c http.followRedirects=false fetch --quiet --no-tags --depth=1 origin "$revision"
    test "$(git -C "$directory" rev-parse FETCH_HEAD)" = "$revision"
    test "$(git -C "$directory" rev-parse FETCH_HEAD^{tree})" = "$tree"
    git -C "$directory" checkout --quiet --detach "$revision"
}
fetch_exact "$work/app" intelliman 82928a2a3a71c6b560dc000def56a84ad035dc77 fe42cd14c1507a7e061dcc09f67562387a1dcdbd
# Independently checked fixture and ordinary action-regression source blobs.
test "$(git -C "$work/app" rev-parse HEAD:tests/Intelliman.Server.Tests/DashboardAzureFixtureTests.cs)" = 1669cf06e96abe7c79909ebbc75bca9837902e6b
test "$(git -C "$work/app" rev-parse HEAD:tests/Intelliman.Server.Tests/ReplayOperatorEndpointTests.cs)" = 375a6d3c54f22ca205119223fe9777c38a71971a
# Framework tree is an independently read-back pinned public source commit.
fetch_exact "$work/framework" Niobium 97a5384e5ebee254d0b79418cc7a8bad0aa54234 d88e992e1f1c9898330d5f7f718196e9b58668cb
fetch_exact "$work/runner" intelliman "$runnerRev" "$runnerTree"
fixture="$work/runner/scripts/direct/dashboard-fixture"
(cd "$fixture"; printf '%s  packages.sha256\n%s  locks.sha256\n%s  restore-build.sh\n%s  downloader.sha256\n' "$packageHash" "$lockHash" "$buildHash" "$downloadHash" | sha256sum --check --strict --status)
(cd "$fixture"; sha256sum --check --strict --status downloader.sha256)
# Isolate the package-free SDK bootstrap itself from the app/MSBuild tree.
mkdir -m700 "$work/downloader-src" "$work/bootstrap-home"
cp "$fixture/downloader/"{RawPackages.cs,RawPackages.csproj} "$work/downloader-src/"
printf '<configuration><packageSources><clear/></packageSources><fallbackPackageFolders><clear/></fallbackPackageFolders></configuration>' > "$work/Bootstrap.NuGet.Config"
(
  export HOME="$work/bootstrap-home" DOTNET_CLI_HOME="$work/bootstrap-home" NUGET_PACKAGES="$work/bootstrap-packages" NUGET_HTTP_CACHE_PATH="$work/bootstrap-http"
  unset NUGET_FALLBACK_PACKAGES NUGET_CREDENTIALPROVIDERS_PATH NUGET_PLUGIN_PATHS
  timeout --kill-after=5s 55s dotnet restore "$work/downloader-src/RawPackages.csproj" --configfile "$work/Bootstrap.NuGet.Config" -p:RestorePackagesWithLockFile=false -p:RestoreLockedMode=false
  timeout --kill-after=5s 55s dotnet build "$work/downloader-src/RawPackages.csproj" -c Release --no-restore --disable-build-servers -m:1 -p:UseSharedCompilation=false -o "$work/downloader"
  test ! -d "$work/bootstrap-packages" || test "$(find "$work/bootstrap-packages" -type f -name '*.nupkg' | wc -l)" = 0
  remaining=$((595-SECONDS)); (( remaining > 0 ))
  timeout --kill-after=5s "${remaining}s" dotnet "$work/downloader/RawPackages.dll" "$fixture/packages.sha256" "$work/feed"
)
remaining=$((595-SECONDS)); (( remaining > 0 ))
timeout --kill-after=5s "${remaining}s" bash "$fixture/restore-build.sh" "$work" "$work/app" "$work/framework" "$fixture"
# No app/worker start. Reserve 270s for the exactly one 240s test plus shutdown.
(( SECONDS <= 600 ))
export INTELLIMAN_DASHBOARD_FIXTURE_MODE=isolated-fictional-dashboard-once
export INTELLIMAN_DASHBOARD_FIXTURE_NONCE="$nonce" INTELLIMAN_DASHBOARD_FIXTURE_ACCOUNT="$account" INTELLIMAN_DASHBOARD_FIXTURE_IDENTITY="$client"
timeout --kill-after=5s 265s dotnet "$work/app/tests/Intelliman.Server.Tests/bin/Release/net10.0/Intelliman.Server.Tests.dll" --minimum-expected-tests 1 --filter 'FullyQualifiedName=Intelliman.Server.Tests.DashboardAzureFixtureTests.RealAzurePrivateEndpointEvidenceAndBoundedAdmission'
echo 'PASS native fictional dashboard detailed status and paused same-job resume audit (exact one selected test).'
