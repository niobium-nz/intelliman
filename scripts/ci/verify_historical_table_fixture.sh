#!/usr/bin/env bash
# Reproduce exact historical admin/replay product fixture closed-source
# checks against the pinned official packages and static ARM model.
# Package/signature/audit reads require public NuGet; build and fictional
# tests/model execute in separate nonroot, loopback-only namespaces.
# Never invoke job-start.sh or a native actual test, or access Azure.
set -Eeuo pipefail
trap 'echo "Historical Table fixture refused at checked helper line $LINENO." >&2' ERR
umask 077
scenario="${1:?fixed historical scenario}"
work="$(realpath "${2:?disposable work root}")"
output="$(realpath "${3:?empty output directory}")"
test "$(dotnet --version)" = 10.0.405
test -d "$output" && test "$(find "$output" -mindepth 1 -maxdepth 1 | wc -l)" = 0
case "$scenario" in
  group-admin)
    source=135ec4c74a5ff2f740b4c02f536e272f91a6765f
    tree=008b3eaa9099d832d58e11349113cc9a25a7458d
    name=group-admin-fixture
    build_sha=73a1697ea0c6f73c40136b2c6a58246e33c490aeaa5ad0f939f438f3f4585bc1
    arm_sha=de7d88dfb17b54711843c4e41c4a45d133d115bf39002d661a6c736da5c94b28
    flag=IntellimanGroupAdminAzureFixture
    filter='FullyQualifiedName~GroupAdminDurableCompositionTests&FullyQualifiedName!~ActualAzureFreshHostAuditAndNoSecondProviderInvocation'
    count=8
    resource_count=4; grants=1
    actual_receipt=e6a05872698eea1be8ba19513f24fe580bd3e772
    ;;
  replay-custody)
    source=2462494b6f96d8d9f96474cf071e022943491a9c
    tree=b656bab913101ab46d840adab1e31f641f67df69
    name=replay-native-fixture
    build_sha=8861190537748925e7ab77363bb46842072905791a365d52322208a4267663fb
    arm_sha=43442b444f17d3a507328e666ff173ebb8fcfb8c4e7ee26ea79af7493bdfaa16
    flag=IntellimanReplayAzureFixture
    filter='FullyQualifiedName~ReplayOperatorEndpointTests&FullyQualifiedName!~ActualAzureMappedReplayCustodyAndOneUsePermitAcrossFreshHosts'
    count=3
    resource_count=6; grants=2
    actual_receipt=1bf5c875585baa56412a43c533e0be58ac43b202
    ;;
  *) exit 2 ;;
esac
app="$work/app"
fixture="$app/scripts/direct/$name"
check_pin(){
  local dir="$1" head="$2" tree="$3"
  local observed_head observed_tree status
  observed_head="$(git -C "$dir" rev-parse HEAD)"
  observed_tree="$(git -C "$dir" rev-parse 'HEAD^{tree}')"
  status="$(git -C "$dir" status --porcelain --untracked-files=normal)"
  echo "Source checkout $(basename "$dir"): head=$observed_head tree=$observed_tree clean=$([[ -z "$status" ]] && echo true || echo false)"
  test "$observed_head" = "$head"
  test "$observed_tree" = "$tree"
  # Historical repositories contain tracked CRLF files whose current
  # checkout attributes can report normalization-only worktree changes.
  # Verify each reported tracked file against its actual immutable Git
  # blob, restore raw bytes only for CRLF-equivalent working files, and
  # reject any substantive, staged, symlink, mode or untracked difference.
  python3 -B - "$dir" <<'PYCODE'
import os,pathlib,stat,subprocess,sys
root=pathlib.Path(sys.argv[1]).resolve()
def git(*args):
    return subprocess.run(["git","-C",str(root),*args],capture_output=True,check=True).stdout
assert git("diff","--cached","--name-only","-z","HEAD")==b""
rows=[x for x in git("status","--porcelain","-z","--untracked-files=normal").split(b"\0") if x]
restored=0
for row in rows:
    assert row.startswith(b" M "), "Non-normalization checkout status refused: "+row[:2].decode()
    name=row[3:].decode("utf-8",errors="strict")
    path=root/name
    assert path.is_file() and not path.is_symlink() and path.resolve()==path and path.is_relative_to(root)
    entry=git("ls-tree","-z","HEAD","--",name).rstrip(b"\0")
    meta,observed=entry.split(b"\t",1);mode,kind,sha=meta.split()
    assert os.fsdecode(observed)==name and kind==b"blob" and mode in (b"100644",b"100755")
    assert bool(path.stat().st_mode&stat.S_IXUSR)==(mode==b"100755")
    original=git("cat-file","blob",sha.decode("ascii"))
    working=path.read_bytes()
    assert original==working or original.replace(b"\r\n",b"\n")==working.replace(b"\r\n",b"\n"), "Substantive checkout difference refused."
    if original!=working:path.write_bytes(original);restored+=1
    assert path.read_bytes()==original
print("Exact dirty-source Git-blob readback: "+str(len(rows))+", raw newline-restored: "+str(restored)+".")
PYCODE
}
check_pin "$app" "$source" "$tree"
(
  cd "$fixture"
  printf '%s  %s\n'     9f38ed1096e73f2d2ad9f6378648929d56d0e2813b52509e03cb591647b80803 packages.sha256     b810a827eee759942bfebd9c2117a700ba5a74a2761ccf890ac91cc436076a65 locks.sha256     "$build_sha" restore-build.sh     b7160ca99e626e5f15597f1777c2fd6a5e7f60506ace3730aa3a14d8fe4047d1 downloader.sha256 | sha256sum --check --strict
  sha256sum --check --strict downloader.sha256
)
(cd "$app"; sha256sum --check --strict "$fixture/locks.sha256")
test ! -e "$work/feed" && test ! -e "$work/packages" && test ! -e "$work/build-home"
mkdir -m700 "$work/feed" "$work/build-home"
python3 -B - "$fixture/packages.sha256" <<'PACKAGE'
import pathlib,re,sys
rows=pathlib.Path(sys.argv[1]).read_text().splitlines()
assert len(rows)==138
names=set()
for row in rows:
    m=re.fullmatch(r"([a-f0-9]{64})  (\./[a-z0-9._-]+/[a-z0-9._-]+/([a-z0-9._-]+\.nupkg))",row)
    assert m and m[3] not in names
    names.add(m[3])
PACKAGE
download(){
  local sha="$1" path="$2" file="${2##*/}"
  [[ "$sha" =~ ^[0-9a-f]{64}$ && "$path" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]]
  test ! -e "$work/feed/$file"
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https'     --connect-timeout 10 --max-time 75 "https://api.nuget.org/v3-flatcontainer/${path#./}" -o "$work/feed/$file"
  printf '%s  %s\n' "$sha" "$work/feed/$file" | sha256sum --check --strict --status
}
export work
export -f download
xargs -r -n 2 -P 6 bash -c 'set -euo pipefail; download "$1" "$2"' _ < "$fixture/packages.sha256"
test "$(find "$work/feed" -maxdepth 1 -type f -name '*.nupkg' | wc -l)" = 138
compiler="$work/bicep-0.49.2"
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https'   --connect-timeout 10 --max-time 60 https://github.com/Azure/bicep/releases/download/v0.49.2/bicep-linux-x64 -o "$compiler"
printf '%s  %s\n' 0ab9de90c2493f206f8281bae74f9ee2d5ed3605548dab1adf41fef185e1f7c5 "$compiler" | sha256sum --check --strict --status
chmod 700 "$compiler"

# Historical helper requires signed WAHA and live public NuGet audit
# metadata, including fail-closed vulnerability warnings; do not weaken
# these checks merely to isolate the actual executable tests.
clean=(PATH="$PATH" HOME="$work/build-home" USER="$(id -un)" LANG=C.UTF-8
    DOTNET_CLI_HOME="$work/build-home" DOTNET_NOLOGO=1 DOTNET_CLI_TELEMETRY_OPTOUT=1
    NUGET_PACKAGES="$work/packages" NUGET_HTTP_CACHE_PATH="$work/http-cache" MSBUILDDISABLENODEREUSE=1 "$flag=true")
public_metadata(){ /usr/bin/env -i "${clean[@]}" "$@"; }
offline(){
  sudo /usr/bin/unshare --net --setuid "$(id -u)" --setgid "$(id -g)" --     /usr/bin/env -i "${clean[@]}" "$@"
}
outside_net="$(readlink /proc/self/ns/net)"
outside_uid="$(id -u)"
outside_gid="$(id -g)"
test "$outside_uid" != 0
offline python3 -B -E -s - "$outside_net" "$outside_uid" "$outside_gid" <<'ISOLATION'
import os,socket,sys
uid,gid=int(sys.argv[2]),int(sys.argv[3])
assert os.getuid()==os.geteuid()==uid and uid!=0
assert os.getgid()==os.getegid()==gid
assert os.readlink("/proc/self/ns/net")!=sys.argv[1]
assert {name for _,name in socket.if_nameindex()}=={"lo"}
assert not {k for k in os.environ if k.startswith(("AZURE_","ARM_","GH_","GITHUB_","ACTIONS_","OPENAI_","INTELLIMAN_ADMIN_FIXTURE_","INTELLIMAN_REPLAY_FIXTURE_"))}
print("Nonroot isolated network namespace and no provider/GitHub/Azure identity or actual fixture mode.")
ISOLATION
public_metadata dotnet nuget verify "$work/feed/niobium.whatsapp.waha.5.0.122.nupkg" --all
cat > "$work/NuGet.Config" <<XML
<configuration><packageSources><clear/><add key="fixture-flat" value="$work/feed"/></packageSources><auditSources><clear/><add key="nuget.org" value="https://api.nuget.org/v3/index.json" protocolVersion="3"/></auditSources><fallbackPackageFolders><clear/></fallbackPackageFolders></configuration>
XML
mkdir -p "$work/build-home/.nuget/NuGet"
cp "$work/NuGet.Config" "$work/build-home/.nuget/NuGet/NuGet.Config"
cp "$work/NuGet.Config" "$app/NuGet.Config"
project="$app/tests/Intelliman.Server.Tests/Intelliman.Server.Tests.csproj"
(
  cd "$app"
  public_metadata dotnet restore "$project" --configfile "$work/NuGet.Config" --packages "$work/packages" --locked-mode --no-http-cache -p:RestoreFallbackFolders= -p:RestoreAdditionalProjectSources= -p:NuGetAudit=true -p:NuGetAuditMode=all '-p:WarningsAsErrors=NU1900%3BNU1901%3BNU1902%3BNU1903%3BNU1904' -m:1 -nr:false
  (cd "$work/packages"; sha256sum --check --strict --status "$fixture/packages.sha256")
  test "$(find "$work/packages" -name '*.nupkg' -type f | wc -l)" = 138
  sha256sum --check --strict "$fixture/locks.sha256"
  offline dotnet build "$project" -c Release --no-restore --disable-build-servers -m:1 -p:UseSharedCompilation=false
  offline dotnet "$app/tests/Intelliman.Server.Tests/bin/Release/net10.0/Intelliman.Server.Tests.dll" --minimum-expected-tests "$count" --filter "$filter" | tee "$output/fictional-test-summary.txt"
)
# The historical proof names an exact selected count, not merely a
# successful process/minimum. Refuse missing, duplicate or changed test
# summary counters before creating any passing aggregate evidence.
python3 -B - "$output/fictional-test-summary.txt" "$count" <<'TESTCOUNTS'
import pathlib,re,sys
raw=pathlib.Path(sys.argv[1]).read_text()
text=re.sub(r"\x1b\[[0-9;]*[A-Za-z]","",raw)
count=int(sys.argv[2])
assert text.count("Test run summary: Passed!")==1
for key,expected in (("total",count),("failed",0),("succeeded",count),("skipped",0)):
    found=re.findall(r"^\s*"+key+r":\s*([0-9]+)\s*$",text,re.MULTILINE)
    assert found==[str(expected)], "Exact fictional test count refused: "+key
TESTCOUNTS
# Retain only fictional test output and the statically verified public ARM.
offline "$compiler" build "$fixture/job.bicep" --no-restore --outfile "$output/compiled-arm.json"
test "$(sha256sum "$output/compiled-arm.json" | cut -d' ' -f1)" = "$arm_sha"
offline python3 -B -E -s "$fixture/check_model.py" "$output/compiled-arm.json"
jq -n --arg scenario "$scenario" --arg source "$source" --arg tree "$tree" --arg workflow "$(git rev-parse HEAD)"   --arg arm "$arm_sha" --arg actualReceipt "$actual_receipt" --argjson tests "$count"   --argjson resources "$resource_count" --argjson grants "$grants"   '{scenario:$scenario,pinnedSource:$source,pinnedTree:$tree,workflowSource:$workflow,compiledArmSha256:$arm,
    historicalNativeReceiptSource:$actualReceipt,verifiedPublicPackages:138,lockedProjects:4,offlineFixtureTests:$tests,
    exactStaticResources:$resources,exactChildGrants:$grants,signatureAndAuditVerified:true,
    networkDisabledBuildAndTests:true,nativeAzureExecution:false,providerCalls:false}' > "$output/fixture-proof.json"
echo "PASS $scenario historical exact source, signed locked graph, nonroot network-disabled fictional test and static model."
