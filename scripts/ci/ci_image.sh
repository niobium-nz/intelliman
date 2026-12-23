#!/usr/bin/env bash
# IM-111 (#17). Build and test a runner-local archive. No registry login or push.
set -euo pipefail
: "${RUNNER_TEMP:?}" "${TAG:?}" "${IMAGE:?}" "${GITHUB_OUTPUT:?}" "${GITHUB_STEP_SUMMARY:?}"
[[ "$IMAGE" = docker.io/niobiumnz/intelliman && "$TAG" =~ ^(poc|verify)-[0-9a-f]{40}-[0-9]+-[0-9]+$ ]] || {
    echo "Unexpected image repository or build tag." >&2
    exit 1
}

dotnet restore src/Intelliman.Server --locked-mode
dotnet publish src/Intelliman.Server --configuration Release --no-restore \
  -t:PublishContainer -p:ContainerRuntimeIdentifier=linux-x64 \
  -p:DebugSymbols=false -p:DebugType=None -p:UseAppHost=false \
  -p:ContainerImageTag="$TAG" -p:ContainerArchiveOutputPath="$RUNNER_TEMP/server.tar"
docker load --input "$RUNNER_TEMP/server.tar"
image_id=$(docker image inspect "$IMAGE:$TAG" --format '{{.Id}}')
[[ "$image_id" =~ ^sha256:[0-9a-f]{64}$ ]] || {
    echo "The local Docker image ID is invalid." >&2
    exit 1
}
test "$(docker image inspect "$image_id" --format '{{index .Config.Labels "nz.co.niobium.intelliman.page-trial"}}')" = 1
test "$(docker image inspect "$image_id" --format '{{index .Config.Labels "nz.co.niobium.intelliman.edge-identity-check"}}')" = 1
bash scripts/ci/check_image.sh "$image_id"
bash scripts/ci/check_relay.sh "$image_id"
echo "image_id=$image_id" >> "$GITHUB_OUTPUT"
echo "tag=$TAG" >> "$GITHUB_OUTPUT"
echo "Checked 14 profiles and the isolated Direct relay on $IMAGE:$TAG ($image_id) on Linux AMD64." >> "$GITHUB_STEP_SUMMARY"
