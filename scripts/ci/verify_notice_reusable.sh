#!/usr/bin/env bash
# Offline proof only. No Azure/provider calls.
set -euo pipefail
umask 077
root="$(git rev-parse --show-toplevel)"
source="$(realpath "${1:?historical source checkout}")"
output="$(realpath "${2:?private output directory}")"
test "$(git -C "$root" rev-parse HEAD)" = "$GITHUB_SHA"
test "$(git -C "$source" rev-parse HEAD)" = 877519124673b841866806610d5dc0b76f76b5df
test "$(git -C "$source" rev-parse 'HEAD^{tree}')" = 16912be3b1a053adc451a7fbd80ba29ed6c42787
test "$(dotnet --version)" = 10.0.405
test -d "$output" && test "$(find "$output" -mindepth 1 -maxdepth 1 | wc -l)" = 0
work="$(mktemp -d "${RUNNER_TEMP:?}/intelliman-notice-reusable.XXXXXX")"
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/feed"
source "$root/scripts/direct/notice-hosted-reusable/overlay.sh"
prepare_overlay "$source" "$work/fixture"
while read -r sha path; do
  [[ "$sha" =~ ^[0-9a-f]{64}$ && "$path" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]]
  file="${path##*/}"; test ! -e "$work/feed/$file"
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 30 "https://api.nuget.org/v3-flatcontainer/${path#./}" -o "$work/feed/$file"
  (cd "$work/feed"; printf '%s  %s\n' "$sha" "$file" | sha256sum --check --strict --status)
done < "$work/fixture/packages.sha256"
bash "$work/fixture/restore-build.sh" "$work" "$source" "$work/fixture"
dotnet "$work/offline/NoticeFixture.dll" --self-test-real-clock
python3 -B -E -s "$root/scripts/ci/notice_reusable_model.py" write "$output" "$GITHUB_SHA"
