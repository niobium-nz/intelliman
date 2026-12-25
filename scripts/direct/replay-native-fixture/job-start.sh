#!/usr/bin/env bash
set -euo pipefail
umask 077
rev="${1:?exact revision}"; tree="${2:?exact tree}"; manifest="${3:?package manifest hash}"; locks="${4:?locks manifest hash}"; build="${5:?build script hash}"; downloader="${6:?downloader hash}"; nonce="${7:?nonce}"; client="${8:?exact UAMI}"
[[ "$rev" =~ ^[0-9a-f]{40}$ && "$tree" =~ ^[0-9a-f]{40}$ && "$manifest" =~ ^[0-9a-f]{64}$ && "$locks" =~ ^[0-9a-f]{64}$ && "$build" =~ ^[0-9a-f]{64}$ && "$downloader" =~ ^[0-9a-f]{64}$ && "$nonce" =~ ^[0-9a-f]{16}$ && "$client" =~ ^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$ && "$client" != 00000000-0000-0000-0000-000000000000 ]]
test "$(uname -m)" = x86_64;test "$(dotnet --version)" = 10.0.405
[[ -n "${IDENTITY_ENDPOINT:-}" && -n "${IDENTITY_HEADER:-}" ]]
work=$(mktemp -d /tmp/im31replay.XXXXXXXX);trap 'rm -rf -- "$work"' EXIT
mkdir -m700 "$work/feed" "$work/git-home";export HOME="$work/git-home" GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 DOTNET_CLI_TELEMETRY_OPTOUT=1
unset AZURE_CLIENT_SECRET AZURE_FEDERATED_TOKEN_FILE AZURE_CLIENT_CERTIFICATE_PATH GIT_ASKPASS SSH_ASKPASS GIT_SSH_COMMAND GIT_PROXY_COMMAND GIT_CONFIG_COUNT GIT_CONFIG_GLOBAL GIT_CONFIG_SYSTEM GIT_CONFIG_PARAMETERS GIT_DIR GIT_WORK_TREE
 git init -q "$work/app"
timeout --kill-after=5s 85s git -C "$work/app" -c credential.helper= -c http.followRedirects=false fetch --quiet --no-tags --depth=1 https://github.com/niobium-nz/intelliman.git "$rev"
test "$(git -C "$work/app" rev-parse FETCH_HEAD)" = "$rev";test "$(git -C "$work/app" rev-parse FETCH_HEAD^{tree})" = "$tree"
git -C "$work/app" remote add origin https://github.com/niobium-nz/intelliman.git;git -C "$work/app" checkout --quiet --detach "$rev"
fixture="$work/app/scripts/direct/replay-native-fixture"
(cd "$fixture";printf '%s  packages.sha256\n%s  locks.sha256\n%s  restore-build.sh\n%s  downloader.sha256\n' "$manifest" "$locks" "$build" "$downloader" | sha256sum --check --strict --status;sha256sum --check --strict --status downloader.sha256)
mkdir -m700 "$work/downloader-src" "$work/bootstrap-home"
cp "$fixture/downloader/"{RawPackages.cs,RawPackages.csproj} "$work/downloader-src/"
printf '<configuration><packageSources><clear/></packageSources><fallbackPackageFolders><clear/></fallbackPackageFolders></configuration>' > "$work/Bootstrap.NuGet.Config"
(
 export HOME="$work/bootstrap-home" DOTNET_CLI_HOME="$work/bootstrap-home" NUGET_PACKAGES="$work/bootstrap-packages"
 unset NUGET_FALLBACK_PACKAGES NUGET_CREDENTIALPROVIDERS_PATH NUGET_PLUGIN_PATHS
 timeout --kill-after=5s 55s dotnet restore "$work/downloader-src/RawPackages.csproj" --configfile "$work/Bootstrap.NuGet.Config" -p:RestorePackagesWithLockFile=false -p:RestoreLockedMode=false
 timeout --kill-after=5s 55s dotnet build "$work/downloader-src/RawPackages.csproj" -c Release --no-restore --disable-build-servers -m:1 -p:UseSharedCompilation=false -o "$work/downloader"
 test ! -d "$work/bootstrap-packages" || test "$(find "$work/bootstrap-packages" -name '*.nupkg' -type f | wc -l)" = 0
 remaining=$((595-SECONDS));(( remaining > 0 ));timeout --kill-after=5s "${remaining}s" dotnet "$work/downloader/RawPackages.dll" "$fixture/packages.sha256" "$work/feed"
)
remaining=$((595-SECONDS));(( remaining > 0 ));timeout --kill-after=5s "${remaining}s" bash "$fixture/restore-build.sh" "$work" "$work/app"
(( SECONDS <= 600 ));export INTELLIMAN_REPLAY_FIXTURE_MODE=isolated-fictional-replay-once INTELLIMAN_REPLAY_FIXTURE_NONCE="$nonce" INTELLIMAN_REPLAY_FIXTURE_ACCOUNT=intellimanstdtest INTELLIMAN_REPLAY_FIXTURE_GATE="im31gate$nonce" INTELLIMAN_REPLAY_FIXTURE_TABLE="im31replay$nonce" INTELLIMAN_REPLAY_FIXTURE_IDENTITY="$client"
timeout --kill-after=5s 265s dotnet "$work/app/tests/Intelliman.Server.Tests/bin/Release/net10.0/Intelliman.Server.Tests.dll" --minimum-expected-tests 1 --filter 'FullyQualifiedName=Intelliman.Server.Tests.ReplayOperatorEndpointTests.ActualAzureMappedReplayCustodyAndOneUsePermitAcrossFreshHosts'
echo 'PASS native replay custody fixture exactly one selected test.'
