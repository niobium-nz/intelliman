#!/usr/bin/env bash
# IM-111 (#17). Check the reviewed publication before any Azure login.
set -euo pipefail
case "${1:-legacy}" in
  legacy) record=scripts/ci/direct-release.json ;;
  catalog) record=scripts/ci/catalog-release.json ;;
  *) echo "Choose legacy or catalog release" >&2; exit 2 ;;
esac
test "$#" -le 1
test -f "$record" && test ! -L "$record"
jq -e '
  keys == ["attempt","image","image_id","run","source"]
  and (.source | test("^[0-9a-f]{40}\\z"))
  and (.image | test("^docker[.]io/niobiumnz/intelliman@sha256:[0-9a-f]{64}\\z"))
  and (.image_id | test("^sha256:[0-9a-f]{64}\\z"))
  and ([.run,.attempt] | all(type == "number" and (tostring | test("^[1-9][0-9]{0,14}\\z"))))
' "$record" >/dev/null
source_sha=$(jq -r .source "$record")
run=$(jq -r .run "$record")
attempt=$(jq -r .attempt "$record")
base="repos/niobium-nz/intelliman/actions/runs/$run/attempts/$attempt"

# Only the Server projects and build inputs must be unchanged. Deployment
# checks, AppHost templates and documentation can advance independently.
git merge-base --is-ancestor "$source_sha" HEAD
git diff --exit-code --quiet "$source_sha" HEAD -- src ':!src/Intelliman.AppHost' \
    ':(top,glob)*.props' ':(top,glob)*.targets' NuGet.Config global.json .gitattributes
gh api "$base" | jq -e --arg source "$source_sha" '
  .head_sha == $source and .head_branch == "main" and .event == "workflow_dispatch"
  and .path == ".github/workflows/server-image.yml" and .conclusion == "success"
' >/dev/null
gh api "$base/jobs" | jq -e '
  [.jobs[] | select(.name == "Publish the tested image to Docker Hub" and .conclusion == "success")
    | .steps[] | select(.name == "Pull anonymously by digest and compare with the checked image"
                       and .conclusion == "success")] | length == 1
' >/dev/null
echo "PASS - Server inputs match protected publication $run attempt $attempt."
