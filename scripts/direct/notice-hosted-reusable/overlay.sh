# Reviewed overlay: one account literal in the historical fixture manifest.
# Frozen source and packages are otherwise byte-for-byte historical.
prepare_overlay() {
  local source="$1" dest="$2" pinned name
  test "$(git -C "$source" rev-parse HEAD)" = 877519124673b841866806610d5dc0b76f76b5df
  test "$(git -C "$source" rev-parse 'HEAD^{tree}')" = 16912be3b1a053adc451a7fbd80ba29ed6c42787
  # Historical checkout intentionally has CRLF-normalized C# files; the
  # immutable pinned bytes below and sources.sha256 independently enforce
  # the exact proof inputs. Reject semantic/staged/untracked changes.
  git -C "$source" diff --ignore-cr-at-eol --quiet
  git -C "$source" diff --cached --quiet
  test -z "$(git -C "$source" ls-files --others --exclude-standard)"
  pinned="$source/scripts/direct/notice-hosted-fixture"
  (cd "$pinned"; sha256sum --check --strict --status <<'PINNED_FIXTURE_HASHES'
2c5ea1a7ae40264559579dfdc7303f8cfaadb885a4ed3fb18ed18a5dd570a290  restore-build.sh
71ba886d014499fb71305f4421b597e52fb5b13a278d23960481d4a2a8a11288  NoticeFixture.csproj
ed931ba01dc42ad8a68ca7c4758b486b87e00f3943d36c06ced23cfa0b4f7f5a  Program.cs
7e5b5b6b6b7478d291403268145e369223b43f30fee1d61c1922e2a430573650  RealRun.cs
63582d3d59989cc7300a35c4910390dc91a6cbb416280de74bc80a69e1d9a227  OfflineWire.cs
f4ae311ef7ac5599d544773ecd50add1df195a641ae0d1240799f523cd734c6a  packages.sha256
7ae8ae1a22afdb9fdd2b4840ee6ff8e34b298d776a75a8ac3dbe836eddfa132d  sources.sha256
ac44491f992988e2fd3b12c44a93d38b4fb1171296ce139519f3ef1e1b030df9  FixtureManifest.cs
PINNED_FIXTURE_HASHES
  )
  mkdir -m700 "$dest"
  for name in restore-build.sh NoticeFixture.csproj Program.cs RealRun.cs OfflineWire.cs packages.sha256 sources.sha256; do
    cp "$pinned/$name" "$dest/$name"
    cmp -s "$pinned/$name" "$dest/$name"
  done
  printf '%s  %s\n' ac44491f992988e2fd3b12c44a93d38b4fb1171296ce139519f3ef1e1b030df9 "$pinned/FixtureManifest.cs" | sha256sum --check --strict --status
  test "$(grep -o intellimanstdtest "$pinned/FixtureManifest.cs" | wc -l)" = 1
  sed 's/intellimanstdtest/intellimanfixturetest/' "$pinned/FixtureManifest.cs" > "$dest/FixtureManifest.cs"
  printf '%s  %s\n' 74edbee938465017ea390394b313b95bf9b56ab35f9901d6aa3b5588caeb139e "$dest/FixtureManifest.cs" | sha256sum --check --strict --status
}
