#!/usr/bin/env bash
# No Azure use. Inputs are an exact public-source checkout, reviewed fixture
# locks and an independent raw hash-verified flat NuGet feed.
set -euo pipefail
umask 077
work=$(realpath "${1:?new private work root}")
app=$(realpath "${2:?exact app source}")
framework=$(realpath "${3:?exact framework source}")
fixture=$(realpath "${4:?reviewed fixture runner directory}")
[[ "$app" == "$work/app" && "$framework" == "$work/framework" ]]
test "$(dotnet --version)" = 10.0.405
[[ ! -e "$work/packages" && ! -e "$work/build-home" ]]
mkdir -m700 "$work/build-home"
export HOME="$work/build-home" DOTNET_CLI_HOME="$work/build-home" DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
export NUGET_PACKAGES="$work/packages" NUGET_HTTP_CACHE_PATH="$work/http-cache" NUGET_PLUGINS_CACHE_PATH="$work/plugins-cache"
export MSBUILDDISABLENODEREUSE=1
unset NUGET_FALLBACK_PACKAGES NUGET_CREDENTIALPROVIDERS_PATH NUGET_PLUGIN_PATHS NUGET_CERT_REVOCATION_MODE
unset NiobiumReliabilitySourceRoot NiobiumAISourceRoot NiobiumAIPackageVersion NiobiumWahaHistory NiobiumWahaInvitation IntellimanDashboardAzureFixture BUILD_BUILDNUMBER
# App/Framework original source locks remain unchanged in Git; replace only the
# disposable clones with exact independently reviewed fixture graph locks.
(cd "$fixture"; sha256sum --check --strict --status locks.sha256)
while read -r digest path; do
  [[ "$digest" =~ ^[0-9a-f]{64}$ && "$path" =~ ^locks/(app|framework)/[A-Za-z0-9._/-]+/packages\.lock\.json$ ]]
  relative="${path#locks/}"
  test "${relative#../}" = "$relative"; [[ "$relative" != *'/../'* && "$relative" != *'/./'* ]]
  test -d "$(dirname "$work/$relative")"
  cp -- "$fixture/$path" "$work/$relative"
done < "$fixture/locks.sha256"
while read -r digest path; do
  [[ "$digest" =~ ^[0-9a-f]{64}$ && "$path" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]]
  printf '%s  %s\n' "$digest" "${path##*/}"
done < "$fixture/packages.sha256" > "$work/flat.sha256"
test "$(wc -l < "$work/flat.sha256")" = "$(sort -u -k2 "$work/flat.sha256" | wc -l)"
test "$(find "$work/feed" -maxdepth 1 -type f | wc -l)" = "$(wc -l < "$work/flat.sha256")"
(cd "$work/feed"; sha256sum --check --strict --status "$work/flat.sha256")
# Package data from an exact raw feed only. Audit remains explicit and online
# to the official NuGet.org advisory source; unavailable audits fail closed.
cat > "$work/NuGet.Config" <<EOF
<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <packageSources><clear/><add key="fixture-flat" value="$work/feed"/></packageSources>
  <auditSources><clear/><add key="nuget.org" value="https://api.nuget.org/v3/index.json" protocolVersion="3"/></auditSources>
  <fallbackPackageFolders><clear/></fallbackPackageFolders>
</configuration>
EOF
cp "$work/NuGet.Config" "$app/NuGet.Config"
cp "$work/NuGet.Config" "$framework/NuGet.Config"
# NuGet SDK resolver needs the same local source; the isolated HOME prevents
# ambient global sources, credentials, caches or package folders.
mkdir -p "$HOME/.nuget/NuGet"
cp "$work/NuGet.Config" "$HOME/.nuget/NuGet/NuGet.Config"
restore_flags=(--configfile "$work/NuGet.Config" --packages "$work/packages" --locked-mode --no-http-cache
  -p:RestoreFallbackFolders= -p:RestoreAdditionalProjectSources= -p:NuGetAudit=true -p:NuGetAuditMode=all
  '-p:WarningsAsErrors=NU1900%3BNU1901%3BNU1902%3BNU1903%3BNU1904' -m:1 -nr:false)
build_flags=(-c Release --no-restore --disable-build-servers -m:1 -p:UseSharedCompilation=false -p:GeneratePackageOnBuild=false)
cd "$framework"
for name in Niobium.WhatsApp.Waha Niobium.Messaging.Dapr Niobium.Messaging.ServiceBus; do
    dotnet restore "$name/$name.csproj" "${restore_flags[@]}" -p:RestorePackagesWithLockFile=true
    dotnet build "$name/$name.csproj" "${build_flags[@]}"
done
cd "$app"
export NiobiumReliabilitySourceRoot="$framework" IntellimanDashboardAzureFixture=true
project=tests/Intelliman.Server.Tests/Intelliman.Server.Tests.csproj
dotnet restore "$project" "${restore_flags[@]}"
dotnet build "$project" "${build_flags[@]}"
# Verify the actual expanded package graph is neither missing nor augmented.
(cd "$work/packages"; sha256sum --check --strict --status "$fixture/packages.sha256")
test "$(find "$work/packages" -type f -name '*.nupkg' | wc -l)" = "$(wc -l < "$fixture/packages.sha256")"
# All graph lock receipts must be unchanged after the locked restores.
while read -r digest path; do
  printf '%s  %s\n' "$digest" "$work/${path#locks/}"
done < "$fixture/locks.sha256" | sha256sum --check --strict --status
# Scope and independently projected fictional rows validated before actual
# execution; no managed identity or Azure data-plane call in either test.
unset INTELLIMAN_DASHBOARD_FIXTURE_MODE INTELLIMAN_DASHBOARD_FIXTURE_NONCE INTELLIMAN_DASHBOARD_FIXTURE_IDENTITY INTELLIMAN_DASHBOARD_FIXTURE_ACCOUNT
dll="$app/tests/Intelliman.Server.Tests/bin/Release/net10.0/Intelliman.Server.Tests.dll"
dotnet "$dll" --minimum-expected-tests 5 --filter 'FullyQualifiedName=Intelliman.Server.Tests.DashboardAzureFixtureTests.FixtureScopeIsExplicitAndCannotNameExistingStorage|FullyQualifiedName=Intelliman.Server.Tests.DashboardAzureFixtureTests.FictionalSeedRowsAreValidWithoutAzure|FullyQualifiedName=Intelliman.Server.Tests.DashboardAzureFixtureTests.MappedPauseRequiresBoundedJsonLengthWithoutAzure|FullyQualifiedName=Intelliman.Server.Tests.ReplayOperatorEndpointTests.ActualPrivateHttpAndNiobiumSdkReplayCustodyAndConditionalClaim|FullyQualifiedName=Intelliman.Server.Tests.ReplayOperatorEndpointTests.MappedSameJobResumeKeepsPauseAndExactIdempotentAuditWithoutProvider'
echo "Exact hash-verified dashboard fixture source graph and 5 offline checks verified."
