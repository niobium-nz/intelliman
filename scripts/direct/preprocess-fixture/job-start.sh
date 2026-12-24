#!/usr/bin/env bash
# For a separately authorized one-shot isolated fixture only. No deploy/start action here.
set -euo pipefail
umask 077
manifest="${1:?manifest}";app="${2:?exact app fixture revision}";framework="${3:?exact shared revision}";ai="${4:?exact AI revision}"
[[ "$app" =~ ^[0-9a-f]{40}$ ]];test "$framework" = 97a5384e5ebee254d0b79418cc7a8bad0aa54234;test "$ai" = 76fd9c55d0b32d8dc4a0f589310abf05c70b8b16
test "$(uname -m)" = x86_64;test "$(dotnet --version)" = 10.0.405
test -n "${IDENTITY_ENDPOINT:-}" && test -n "${IDENTITY_HEADER:-}"
work=/tmp/im126;test ! -e "$work";mkdir -m700 "$work";trap 'rm -rf -- "$work"' EXIT
mkdir "$work/feed" "$work/git-home" "$work/bin"
export HOME="$work/git-home" GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 DOTNET_CLI_TELEMETRY_OPTOUT=1
unset AZURE_CLIENT_SECRET AZURE_FEDERATED_TOKEN_FILE AZURE_CLIENT_CERTIFICATE_PATH OPENAI_API_KEY
fetch(){ local repo=$1 rev=$2 dest=$3;git init -q "$dest";git -C "$dest" -c credential.helper= -c http.followRedirects=false fetch --quiet --no-tags --depth=1 "$repo" "$rev";test "$(git -C "$dest" rev-parse FETCH_HEAD)" = "$rev";git -C "$dest" checkout --quiet --detach "$rev"; }
fetch https://github.com/niobium-nz/intelliman.git "$app" "$work/app"
fetch https://github.com/niobium-nz/Niobium.git "$framework" "$work/framework"
fetch https://github.com/niobium-nz/Niobium.AI.git "$ai" "$work/ai"
fixture="$work/app/scripts/direct/preprocess-fixture"
while read -r sha path;do [[ "$sha" =~ ^[0-9a-f]{64}$ && "$path" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]];file="${path##*/}";test ! -e "$work/feed/$file";curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 30 "https://api.nuget.org/v3-flatcontainer/${path#./}" -o "$work/feed/$file";(cd "$work/feed";printf '%s  %s\n' "$sha" "$file"|sha256sum --check --strict --status);done < "$fixture/packages.sha256"
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 90 https://github.com/dapr/dapr/releases/download/v1.19.3/daprd_linux_amd64-stablecomponents.tar.gz -o "$work/daprd.tar.gz"
echo "9ed36fcfae7af236d8a1a2903f53008cf88f50781669d72877882478e1feceb6  $work/daprd.tar.gz" | sha256sum --check --status
tar -xzf "$work/daprd.tar.gz" -C "$work/bin" daprd
echo "a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35  $work/bin/daprd" | sha256sum --check --status
chmod 700 "$work/bin/daprd"
bash "$fixture/restore-build.sh" "$work" "$fixture"
# Four-minute harness budget plus ten seconds teardown; fail closed if bootstrap too slow.
(( SECONDS <= 950 ))
printf '%s' "$manifest" > "$work/manifest.json"
dotnet "$work/harness/bin/Release/net10.0/Intelliman.Server.Tests.dll" --execute "$work/manifest.json"
