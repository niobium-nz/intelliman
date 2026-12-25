#!/usr/bin/env bash
# Reopen the exact retained #26 public source harness and model. Compile the
# native harness; run only its fictional no-provider self-test with networking
# disabled. No Azure credentials, deployment, Dapr sidecar or --execute.
set -Eeuo pipefail
trap 'echo "Historical preprocessing workflow refused at checked helper line $LINENO." >&2' ERR
umask 077
work="$(realpath "${1:?exact disposable fixture source checkouts}")"
output="$(realpath "${2:?empty receipt directory}")"
sdk="$(dotnet --version)"
echo "Resolved fixture SDK: $sdk"
test "$sdk" = 10.0.405
test -d "$output" && test "$(find "$output" -mindepth 1 -maxdepth 1 | wc -l)" = 0
app=98a56b0ebbae2a4775deabe4314bb3c6357fb493
framework=97a5384e5ebee254d0b79418cc7a8bad0aa54234
ai=76fd9c55d0b32d8dc4a0f589310abf05c70b8b16
model=3e0404e4e077648c978f3e55bf32cce9df0f6f54
management=751f04aa5dfaefeff1289f3bfa24af244de3aff1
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
check_pin "$work/app" "$app" 7dacbdbe34a2e935e14287cf3d588e474684fb5b
check_pin "$work/framework" "$framework" d88e992e1f1c9898330d5f7f718196e9b58668cb
check_pin "$work/ai" "$ai" 3988a57d4972eeff73f0c43cf70a015551d0d477
check_pin "$work/model" "$model" ef568718940f79b915bfc5bcf6d6012396fce10c
check_pin "$work/management" "$management" e037306461f369c3b8d79a9bfe4398f012230240
fixture="$work/app/scripts/direct/preprocess-fixture"
modeldir="$work/model/scripts/direct/preprocess-fixture"
managed="$work/management/scripts/direct/preprocess-fixture"
(
  cd "$fixture"
  sha256sum --check --strict <<'SUMS'
c0b7cb8ce16fe0704ccb9563b32101fd95140a9670811db9d78afbb24c80b905  packages.sha256
2af8c53ef2b2fff14ea42e30bf26f721a18e471b1496c51fd0ec469953344990  app-sources.sha256
99537554d81a05aeac0bc6fde90bbac2be7e07a5f0a3f2595b95ff5ae65f49d4  framework-sources.sha256
7e75308d9f5c6edc6b57ad15a698e07ebfe28bd9c47ea48c80cb72464f3715bc  ai-sources.sha256
021dad6284d87b119b6d6c2353f236739e55385918b35238f5eab52a542b593f  job-start.sh
f2b577b011ca10d2afae6f47ce90c50307a9bb732595e3c1dec298a8c0916815  restore-build.sh
SUMS
)
echo "Source inventory lines app=$(wc -l < "$fixture/app-sources.sha256") shared=$(wc -l < "$fixture/framework-sources.sha256") AI=$(wc -l < "$fixture/ai-sources.sha256")"
test "$(wc -l < "$fixture/app-sources.sha256")" = 156
test "$(wc -l < "$fixture/framework-sources.sha256")" = 140
test "$(wc -l < "$fixture/ai-sources.sha256")" = 44
cmp -s "$fixture/job-start.sh" "$modeldir/job-start.sh"
cmp -s "$modeldir/job.bicep" "$managed/job.bicep"
cmp -s "$modeldir/job-start.sh" "$managed/job-start.sh"

# Raw public archives only, not a guessed dependency restore. Validate
# the exact 236 entries and unique flat names before any fetch.
test ! -e "$work/feed"; mkdir -m700 "$work/feed"
python3 -B - "$fixture/packages.sha256" <<'PY'
import pathlib,re,sys
rows=pathlib.Path(sys.argv[1]).read_text().splitlines()
names=set()
assert len(rows)==236
for row in rows:
    m=re.fullmatch(r"([0-9a-f]{64})  (\./[a-z0-9._-]+/[a-z0-9._-]+/([a-z0-9._-]+\.nupkg))",row)
    assert m and m[3] not in names
    names.add(m[3])
PY
download_package(){
  local sha="$1" path="$2" file="${2##*/}"
  [[ "$sha" =~ ^[0-9a-f]{64}$ && "$path" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]]
  test ! -e "$work/feed/$file"
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
       --connect-timeout 10 --max-time 75 "https://api.nuget.org/v3-flatcontainer/${path#./}" -o "$work/feed/$file"
  printf '%s  %s\n' "$sha" "$work/feed/$file" | sha256sum --check --strict --status
}
export work
export -f download_package
# Parallel independent downloads only; restore/build retains the original
# pinned local helper's one-worker, no-network, fresh cache behavior.
xargs -r -n 2 -P 6 bash -c 'set -euo pipefail; download_package "$1" "$2"' _ < "$fixture/packages.sha256"
test "$(find "$work/feed" -maxdepth 1 -type f -name '*.nupkg' | wc -l)" = 236

compiler="$work/bicep-0.49.2"
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    --connect-timeout 10 --max-time 60 https://github.com/Azure/bicep/releases/download/v0.49.2/bicep-linux-x64 -o "$compiler"
printf '%s  %s\n' 0ab9de90c2493f206f8281bae74f9ee2d5ed3605548dab1adf41fef185e1f7c5 "$compiler" | sha256sum --check --strict --status
chmod 700 "$compiler"

# The exact historical restore helper builds the real harness but invokes
# only its --self-test. Run it and static model verification inside a
# dedicated Linux network namespace with the ordinary runner UID and an
# empty environment (no GitHub/Azure/provider identity).
offline(){
  sudo /usr/bin/unshare --net --setuid "$(id -u)" --setgid "$(id -g)" -- \
    /usr/bin/env -i PATH="$PATH" HOME="$work" USER="$(id -un)" LANG=C.UTF-8 "$@"
}
outside_net="$(readlink /proc/self/ns/net)"
outside_uid="$(id -u)"
outside_gid="$(id -g)"
test "$outside_uid" != 0
offline python3 -B -E -s - "$outside_net" "$outside_uid" "$outside_gid" <<'ISOLATION'
import os,socket,sys
uid,gid=int(sys.argv[2]),int(sys.argv[3])
assert os.getuid()==os.geteuid()==uid and uid!=0, "Offline UID not confirmed."
assert os.getgid()==os.getegid()==gid, "Offline GID not confirmed."
assert os.readlink("/proc/self/ns/net")!=sys.argv[1], "Distinct network namespace not confirmed."
assert {name for _,name in socket.if_nameindex()}=={"lo"}, "Unexpected non-loopback interface."
assert not ({key for key in os.environ if key.startswith(("AZURE_","ARM_","GH_","GITHUB_","ACTIONS_","OPENAI_"))}), "Credential environment not isolated."
print("Nonroot isolated network namespace; loopback alone and no provider/GitHub environment.")
ISOLATION
offline bash "$fixture/restore-build.sh" "$work" "$fixture"
offline "$compiler" build "$modeldir/job.bicep" --no-restore --outfile "$output/compiled-arm.json"
arm_sha="$(sha256sum "$output/compiled-arm.json" | cut -d' ' -f1)"
test "$arm_sha" = 8272bd851aeb10590fa7affaab3d7b9f9000e86fbd9efbab728e2a68e551f41f
offline python3 -B -E -s "$managed/management/verify-management.py" model "$output/compiled-arm.json"
offline python3 -B -E -s "$managed/management/verify-management.py" selftest "$output/compiled-arm.json"

jq -n --arg source "$app" --arg shared "$framework" --arg ai "$ai" --arg model "$model" --arg management "$management" \
  --arg digest "$arm_sha" --arg workflow "$(git rev-parse HEAD)" \
  '{scenario:"preprocess-custody-historical",pinnedFixtureSource:$source,pinnedFramework:$shared,pinnedAI:$ai,
    pinnedModel:$model,pinnedManagement:$management,workflowSource:$workflow,compiledArmSha256:$digest,
    verifiedPublicPackages:236,verifiedSourceFiles:340,networkDisabledSelfTest:true,
    actualOfflineHostComposition:true,realHarnessCompiledOnly:true,historicalModel25CreatesOnly:true,
    nativeAzureExecution:false,providerCalls:false}' > "$output/fixture-proof.json"
echo 'PASS preserved historical typed preprocessing fixture and exact 25-create model; fictional self-test only.'
