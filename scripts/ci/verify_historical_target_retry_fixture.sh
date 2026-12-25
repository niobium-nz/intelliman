#!/usr/bin/env bash
# Reproduce the exact historical changed retry-policy custody harness and
# immutable ARM model. Only official public package/signature/audit reads
# use network. The original bounded helper, both builds and fictional
# --self-test run without a provider/Azure credential or network.
set -Eeuo pipefail
trap 'echo "Historical retry fixture refused at checked helper line $LINENO." >&2' ERR
umask 077
work="$(realpath "${1:?disposable work root}")"
output="$(realpath "${2:?empty output directory}")"
test -d "$output" && test "$(find "$output" -mindepth 1 -maxdepth 1 | wc -l)" = 0
test "$(dotnet --version)" = 10.0.405
source=fc0ca13fc876d347837e8fa29adcc4c3c81dc492
source_tree=81877a92148268fe97d5ad07392da27504d60702
model=bec638bc41ed66df112fe49a1c913276069bea55
model_tree=921ad0ee7054a1fe1748c1c5b5ffbb52a85b7875
app="$work/source"
fixture="$app/scripts/direct/target-retry-fixture"
static="$work/model/scripts/direct/target-retry-fixture"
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
check_pin "$app" "$source" "$source_tree"
check_pin "$work/model" "$model" "$model_tree"
printf '%s  %s\n' d8e5d9ddd5cc1ac41527fc4218a19196534ebee3287a941cc0432a40934562fb "$fixture/packages.sha256" | sha256sum --check --strict
(
  cd "$static"
  sha256sum --check --strict <<'SUMS'
b700f91030f8ead39a925feca7d7fea9e6e12475ef629167f8068771f1e448bb  job-start.sh
6383510e698ef7f40b9cd1a255b4214bcf88e05526c8665d3476f966f9f8d1fa  job.bicep
018408b24122fdf5db954ba239d3a3b0fb3c2b9b9d6af5eb6428484094ced6d6  verify-job.py
SUMS
)
test ! -e "$work/feed" && test ! -e "$work/audit-home" && test ! -e "$work/home" && test ! -e "$work/packages"
mkdir -m700 "$work/feed" "$work/audit-home"
python3 -B - "$fixture/packages.sha256" <<'PACKAGE'
import pathlib,re,sys
rows=pathlib.Path(sys.argv[1]).read_text().splitlines()
assert len(rows)==89
names=set()
for row in rows:
    m=re.fullmatch(r"([a-f0-9]{64})  (\./[a-z0-9._-]+/[a-z0-9._-]+/([a-z0-9._-]+\.nupkg))",row)
    assert m and m[3] not in names
    names.add(m[3])
PACKAGE
download(){
  local sha="$1" path="$2" file="${2##*/}"
  [[ "$sha" =~ ^[a-f0-9]{64}$ && "$path" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]]
  test ! -e "$work/feed/$file"
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https'     --connect-timeout 10 --max-time 75 "https://api.nuget.org/v3-flatcontainer/${path#./}" -o "$work/feed/$file"
  printf '%s  %s\n' "$sha" "$work/feed/$file" | sha256sum --check --strict --status
}
export work
export -f download
xargs -r -n 2 -P 6 bash -c 'set -euo pipefail; download "$1" "$2"' _ < "$fixture/packages.sha256"
test "$(find "$work/feed" -maxdepth 1 -type f -name '*.nupkg' | wc -l)" = 89
compiler="$work/bicep-0.49.2"
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https'     --connect-timeout 10 --max-time 60 https://github.com/Azure/bicep/releases/download/v0.49.2/bicep-linux-x64 -o "$compiler"
printf '%s  %s\n' 0ab9de90c2493f206f8281bae74f9ee2d5ed3605548dab1adf41fef185e1f7c5 "$compiler" | sha256sum --check --strict --status
chmod 700 "$compiler"

# Fresh independent current signature/audit before reproducing the old
# fixture helper's historically offline exact-cache restore. The current
# audit fails closed; the old helper is not edited or treated as audited
# on its own.
clean=(PATH="$PATH" HOME="$work/audit-home" USER="$(id -un)" LANG=C.UTF-8
  DOTNET_CLI_HOME="$work/audit-home" DOTNET_NOLOGO=1 DOTNET_CLI_TELEMETRY_OPTOUT=1
  NUGET_PACKAGES="$work/audit-packages" NUGET_HTTP_CACHE_PATH="$work/audit-http-cache" MSBUILDDISABLENODEREUSE=1)
public_metadata(){ /usr/bin/env -i "${clean[@]}" "$@"; }
for package in niobium.whatsapp.waha niobium.messaging.dapr niobium.messaging.servicebus; do
  public_metadata dotnet nuget verify "$work/feed/$package.5.0.122.nupkg" --all
done
cat > "$work/Audit.NuGet.Config" <<XML
<configuration><packageSources><clear/><add key="fixture-flat" value="$work/feed"/></packageSources><auditSources><clear/><add key="nuget.org" value="https://api.nuget.org/v3/index.json" protocolVersion="3"/></auditSources><fallbackPackageFolders><clear/></fallbackPackageFolders></configuration>
XML
(
  cd "$app"
  public_metadata dotnet restore "$fixture/RetryFixture.csproj" --locked-mode --configfile "$work/Audit.NuGet.Config" --packages "$work/audit-packages" --no-http-cache -p:NuGetAudit=true -p:NuGetAuditMode=all '-p:WarningsAsErrors=NU1900%3BNU1901%3BNU1902%3BNU1903%3BNU1904' -p:RestoreAdditionalProjectSources= -p:RestoreFallbackFolders=
)
(cd "$work/audit-packages"; sha256sum --check --strict --status "$fixture/packages.sha256")
test "$(find "$work/audit-packages" -name '*.nupkg' -type f | wc -l)" = 89
outside_net="$(readlink /proc/self/ns/net)"
outside_uid="$(id -u)"
outside_gid="$(id -g)"
test "$outside_uid" != 0
offline(){
  # The historical callback uses actual Kestrel loopback rather than
  # only TestServer. A fresh network namespace starts with lo down.
  # Bring only that interface up, then drop UID, GID and every capability
  # before executing the exact trusted fixture. No veth, bridge or route
  # to any external interface is created.
  sudo /usr/bin/unshare --net -- /bin/bash -ec '
    uid="$1"; gid="$2"; shift 2
    test "$(/usr/sbin/ip -o link show | wc -l)" = 1
    /usr/sbin/ip -o link show | grep -Eq "^[0-9]+: lo:"
    /usr/sbin/ip link set dev lo up
    exec /usr/bin/setpriv --reuid "$uid" --regid "$gid" --clear-groups       --no-new-privs --bounding-set=-all --inh-caps=-all --ambient-caps=-all -- "$@"
  ' _ "$outside_uid" "$outside_gid" /usr/bin/env -i PATH="$PATH" HOME="$work/audit-home" LANG=C.UTF-8 USER="$(id -un)" "$@"
}
offline python3 -B -E -s - "$outside_net" "$outside_uid" "$outside_gid" <<'ISOLATION'
import os,socket,sys
uid,gid=int(sys.argv[2]),int(sys.argv[3])
assert os.getuid()==os.geteuid()==uid and uid!=0
assert os.getgid()==os.getegid()==gid
assert os.readlink("/proc/self/ns/net")!=sys.argv[1]
assert {name for _,name in socket.if_nameindex()}=={"lo"}
status=dict(line.split(":",1) for line in open("/proc/self/status") if ":" in line)
assert int(status["CapEff"].strip(),16)==0 and status["NoNewPrivs"].strip()=="1"
with socket.socket() as server:
    server.bind(("127.0.0.1",0));server.listen(1)
    with socket.create_connection(server.getsockname(),timeout=2) as client:
        connection,_=server.accept()
        with connection:client.sendall(b"x");assert connection.recv(1)==b"x"
assert not {k for k in os.environ if k.startswith(("AZURE_","ARM_","GH_","GITHUB_","ACTIONS_","OPENAI_","IDENTITY_"))}
print("Nonroot capability-free isolated network namespace; working loopback alone and no Azure/GitHub/provider identity.")
ISOLATION
# Preserve exact original helper and --self-test, never its native
# job-start or real binary execution. The real fixture is compiled only.
offline bash "$fixture/restore-build.sh" "$work" "$app" | tee "$output/fictional-retry-summary.txt"
python3 -B - "$output/fictional-retry-summary.txt" <<'COUNTS'
import pathlib,sys
lines=pathlib.Path(sys.argv[1]).read_text().splitlines()
expected=[
"EVIDENCE synthetic deferred cap=2 initialBackoff=7 maxBackoff=14 attempts=1 partialReceipt=1 siblingReceipts=2 callback=RETRY sweepExamined=0 providerCalls=4 gateCalls=4 targetETagsUnchanged=true",
"EVIDENCE synthetic restarted configuredCap=5 frozenCap=2 beforeDueExamined=0 dueExamined=1 attempts=2 exhausted=true staleETagRejected=true originalPartialReceipt=true siblingETagUnchanged=true providerCalls=5 gateCalls=5",
"EVIDENCE synthetic repair grantedAttempt=3 sameJob=true consumed=true repeatReadbackOnly=true finalCallback=SUCCESS finalSweepExamined=0 targetRows=2 manifestRows=1 cursorRows=1 providerCalls=6 gateCalls=6 earlierReceiptsUnchanged=true siblingETagUnchanged=true"]
assert [s for s in lines if s.startswith("EVIDENCE ")]==expected
assert lines.count("PASS offline target retry mapped callback, native SDK transport fixture; no Azure/provider")==1
assert lines.count("BOOT retry-fixture stage=locked-bootstrap-complete")==1
COUNTS
offline "$compiler" build "$static/job.bicep" --no-restore --outfile "$output/compiled-arm.json"
arm_sha="$(sha256sum "$output/compiled-arm.json" | cut -d' ' -f1)"
test "$arm_sha" = a830e8afe7ad7a65cb2fc8dea896bb3e9c4e1d5a09ae6c2b55ebdd5593ba2e99
offline python3 -B -E -s "$static/verify-job.py" "$output/compiled-arm.json"
jq -n --arg source "$source" --arg tree "$source_tree" --arg model "$model" --arg modelTree "$model_tree"   --arg workflow "$(git rev-parse HEAD)" --arg arm "$arm_sha"   '{scenario:"changed-target-retry-policy",pinnedSource:$source,pinnedTree:$tree,pinnedModel:$model,pinnedModelTree:$modelTree,
    workflowSource:$workflow,compiledArmSha256:$arm,historicalNativeReceiptSource:"0855bbaf938b3bcd0a0a972ad5060fc14d7ddb2e",
    verifiedPublicPackages:89,independentCurrentSignatureAudit:true,fictionalReceiptMarkers:3,exactStaticResources:4,exactChildGrants:1,
    networkDisabledOriginalHelper:true,realHarnessCompiledOnly:true,nativeAzureExecution:false,providerCalls:false}' > "$output/fixture-proof.json"
echo 'PASS exact historical changed target retry-policy custody, three fictional receipt markers, static model, no Azure/provider.'
