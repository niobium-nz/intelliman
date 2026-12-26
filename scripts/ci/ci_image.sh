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
# A normal current image must not claim the retired live one-post trial.
docker image inspect "$image_id" --format '{{json .Config.Labels}}' | jq -e 'has("nz.co.niobium.intelliman.page-trial") | not' >/dev/null
test "$(docker image inspect "$image_id" --format '{{index .Config.Labels "nz.co.niobium.intelliman.edge-identity-check"}}')" = 1
# Check compiled capabilities on the same locally tested image, before any
# optional manual image publication. These flags do not activate workers/routes.
if [[ "${NiobiumWahaHistory:-false}" = true ]]; then
    test "$(docker image inspect "$image_id" --format '{{index .Config.Labels "nz.co.niobium.intelliman.whatsapp-retained-history"}}')" = 1
fi
if [[ "${NiobiumAI:-false}" = true ]]; then
    docker run --rm --pull=never --network none --read-only --entrypoint /bin/bash "$image_id" -ec '
        test -f /app/Niobium.AI.dll
        test -f /app/Niobium.AI.OpenAI.dll
    '
fi
bash scripts/ci/check_image.sh "$image_id"
bash scripts/ci/check_relay.sh "$image_id"
echo "image_id=$image_id" >> "$GITHUB_OUTPUT"
echo "tag=$TAG" >> "$GITHUB_OUTPUT"
echo "Checked 14 profiles and the isolated Direct relay on $IMAGE:$TAG ($image_id) on Linux AMD64." >> "$GITHUB_STEP_SUMMARY"
printf 'Compiled optional adapters: WAHA history=%s, invitation=%s, AI=%s. No worker or route activated.\n' "${NiobiumWahaHistory:-false}" "${NiobiumWahaInvitation:-false}" "${NiobiumAI:-false}" >> "$GITHUB_STEP_SUMMARY"
