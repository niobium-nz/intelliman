#!/usr/bin/env bash
# IM-103 F07 and F08. TEST Edge with TLS Azurite and Dapr on an isolated loopback.
set -euo pipefail
mode=${2:---synthetic}
reader=
edge=
unset f07_key
case "$mode" in
    --synthetic|--whatsapp) ;;
    --whatsapp-reader)
        reader=${3:-}
        [[ $reader =~ ^[a-f0-9]{12,64}$ ]] || { echo 'Expected a paired TEST reader container ID.' >&2; exit 2; }
        mode=--whatsapp
        ;;
    --live) f07_key=${SCRAPECREATORS_API_KEY:?Missing provider key} ;;
    *) echo 'Expected --synthetic, --live, --whatsapp or --whatsapp-reader' >&2; exit 2 ;;
esac
unset SCRAPECREATORS_API_KEY
private=''
binary=${1:?Pass the path to daprd 1.19.3 stablecomponents for Linux AMD64}
tests="$PWD/tests/Intelliman.Server.Tests/bin/Release/net10.0"
test -f "$tests/Intelliman.Server.Tests.dll"
redis='redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe'
azurite='mcr.microsoft.com/azure-storage/azurite@sha256:647c63a91102a9d8e8000aab803436e1fc85fbb285e7ce830a82ee5d6661cf37'
runtime='mcr.microsoft.com/dotnet/aspnet@sha256:de062816ad71665f1ae3704818c92a0cdd49278c5764658f669ec04e3e3202fc'
run=$(cat /proc/sys/kernel/random/uuid)
work=$(mktemp -d)
containers=()
# shellcheck disable=SC2329 # Runs via the EXIT trap.
cleanup() {
    # A prepared runner may never have started, e.g. when the listener times out.
    if [[ -n $edge ]]; then docker container rm -f "$edge" >/dev/null 2>&1 || true; fi
    if (( ${#containers[@]} )); then
        docker stop --time 3 "${containers[@]}" >/dev/null || true
    fi
    if [[ -n $private ]]; then rm -rf -- "$private"; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
trap 'exit 1' INT TERM
# Stage a readable copy for rootless Docker without changing host build permissions.
cp -R "$tests" "$work/tests"
chmod -R a+rX "$work/tests"
install -m755 "$binary" "$work/daprd"
echo "a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35  $work/daprd" | sha256sum --check
mkdir -m755 "$work/components"
cat > "$work/components/edge.yaml" <<'YAML'
apiVersion: dapr.io/v1alpha1
kind: Component
metadata:
  name: intelliman-edge-test-bus
spec:
  type: pubsub.redis
  version: v1
  metadata:
  - name: redisHost
    value: "127.0.0.1:6379"
scopes:
- intelliman-edge-test
YAML

# Per-run test account and certificate. The host-only directory is mode 0700.
# SDK port 10000 uses account-in-path addressing. Use a separate port for the account hostname.
host=devstoreaccount1.blob.localhost
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=$host" -addext "subjectAltName=DNS:$host" \
    -keyout "$work/server.key" -out "$work/server.crt" 2>/dev/null
openssl rand -base64 32 > "$work/azurite-key"
chmod 644 "$work/server.key" "$work/server.crt" "$work/azurite-key" "$work/components/edge.yaml"
common=(--rm --log-driver none --pull=never --read-only --tmpfs "/tmp:rw,noexec,nosuid" --cap-drop=ALL --security-opt no-new-privileges)
common+=(-e "NO_PROXY=$host,localhost,127.0.0.1" -e "no_proxy=$host,localhost,127.0.0.1" -e DOTNET_CLI_TELEMETRY_OPTOUT=1)
broker=$(docker run "${common[@]}" --detach --network none --add-host "$host:127.0.0.1" \
    --user 999:999 --tmpfs /data:rw,noexec,nosuid --entrypoint redis-server "$redis" \
    --bind 127.0.0.1 --save "" --appendonly no)
containers+=("$broker")
common+=(--network "container:$broker")
storage=$(AZURITE_ACCOUNTS="devstoreaccount1:$(cat "$work/azurite-key")" docker run "${common[@]}" \
    --detach --user 1000:1000 --tmpfs /data:rw,noexec,nosuid -e AZURITE_ACCOUNTS \
    --mount "type=bind,source=$work/server.crt,target=/run/server.crt,readonly" \
    --mount type=bind,source="$work/server.key",target=/run/server.key,readonly \
    --entrypoint azurite-blob "$azurite" --location /data --blobHost 127.0.0.1 --blobPort 10443 --silent \
    --cert /run/server.crt --key /run/server.key --skipApiVersionCheck)
containers+=("$storage")
# daprd is the checksum-verified static Linux binary. Use the small pinned Alpine
# image already present for the broker to avoid a second .NET copy on Docker VFS.
sidecar=$(docker run "${common[@]}" --detach --user 1654:1654 -e DAPR_HOST_IP=127.0.0.1 \
    --mount type=bind,source="$work/daprd",target=/opt/daprd,readonly \
    --mount type=bind,source="$work/components",target=/opt/components,readonly \
    --entrypoint /opt/daprd "$redis" --app-id intelliman-edge-test \
    --dapr-listen-addresses 127.0.0.1 --resources-path /opt/components --enable-metrics=false)
containers+=("$sidecar")
ready() {
    docker exec "$sidecar" sh -ec '
        nc -w 2 127.0.0.1 10443 </dev/null >/dev/null
        printf "GET /v1.0/healthz/outbound HTTP/1.0\r\nHost: localhost\r\nConnection: close\r\n\r\n" | nc -w 3 127.0.0.1 3500' 2>/dev/null |
        grep -E '^HTTP/1\.[01] 204 ' >/dev/null
}
for _ in {1..30}; do
    if ready; then break; fi
    sleep 1
done
ready || { echo 'Local Dapr or Azurite failed to start.' >&2; exit 1; }

test_method=FacebookCaptureTests.FacebookOnlyEdgePublishesVerifiedReferencesAsync
run_var=INTELLIMAN_F07_LOCAL_RUN
if [[ $mode == --whatsapp ]]; then
    test_method=WhatsAppCaptureTests.IncomingGroupPairProducesTwoDirectPostsAsync
    run_var=INTELLIMAN_F08_LOCAL_RUN
    test "$(stat --file-system --format=%T /dev/shm)" = tmpfs
    private=$(mktemp -d /dev/shm/intelliman-reader.XXXXXXXX)
    common+=(-e INTELLIMAN_F08_VERIFIED_PAIR=1 --mount "type=bind,source=$private/pair.json,target=/run/verified-pair.json,readonly")
elif [[ $mode == --live ]]; then
    # Wait until the isolated services are ready before spending any credits.
    test "$(stat --file-system --format=%T /dev/shm)" = tmpfs
    private=$(mktemp -d /dev/shm/intelliman-facebook.XXXXXXXX)
    SCRAPECREATORS_API_KEY="$f07_key" python3 -B scripts/poc/facebook_handoff.py capture "$private" "$run"
    unset f07_key
    # Only this file is visible to the non-root test container. The parent stays private.
    chmod 644 "$private/sample.json"
    common+=(-e INTELLIMAN_F07_VERIFIED_PAGE=1 --mount "type=bind,source=$private/sample.json,target=/run/verified-page.json,readonly")
fi

edge_args=("${common[@]}" --user 1654:1654 -w /tmp -e HOME=/tmp -e SSL_CERT_FILE=/run/server.crt
    -e "$run_var=$run" -e ASPNETCORE_TEST_CONTENTROOT_INTELLIMAN_SERVER=/tests
    --mount "type=bind,source=$work/server.crt,target=/run/server.crt,readonly"
    --mount "type=bind,source=$work/azurite-key,target=/run/azurite-key,readonly"
    --mount "type=bind,source=$work/tests,target=/tests,readonly"
    --entrypoint dotnet "$runtime" /tests/Intelliman.Server.Tests.dll --results-directory /tmp/results
    --filter "FullyQualifiedName=Intelliman.Server.Tests.$test_method")

if [[ $mode == --whatsapp ]]; then
    # Reserve the runner before asking anyone to post. Docker validates the bind
    # source on create and resolves it again on start. The handoff uses exclusive create.
    touch "$private/pair.json"
    edge=$(docker create "${edge_args[@]}")
    unlink "$private/pair.json"
    echo "F08 lab prepared." >&2
    capture=(python3 -B scripts/poc/whatsapp_handoff.py capture "$private" "$run")
    if [[ -n $reader ]]; then
        docker exec -i "$reader" node -e "$(cat scripts/poc/whatsapp-reader.cjs)" f08-reader |
            "${capture[@]}"
    else
        "${capture[@]}"
    fi
    chmod 644 "$private/pair.json"
fi

run_edge() {
    if [[ -n $edge ]]; then
        docker start --attach "$edge"
    else
        docker run "${edge_args[@]}"
    fi
}

if [[ $mode != --synthetic ]]; then
    # Test failures can include real post text. Never retain or upload the test output.
    if ! run_edge >/dev/null 2>&1; then
        echo "Check incomplete during isolated Edge processing or media verification." >&2
        exit 1
    fi
    if [[ $mode == --whatsapp ]]; then
        edge=  # --rm disposed of the completed runner.
        docker exec "$broker" redis-cli --json XRANGE dispatchpostcommand - + |
            python3 -B scripts/poc/whatsapp_handoff.py verify "$private" "$run"
        test "$(docker exec "$broker" redis-cli XLEN preprocesspostcommand)" = 0
        echo "PASS run $run in the isolated reader lab. No Azure or external send."
        exit 0
    fi
    docker exec "$broker" redis-cli --json XRANGE dispatchpostcommand - + |
        python3 -B scripts/poc/facebook_handoff.py verify "$private" "$run"
    test "$(docker exec "$broker" redis-cli XLEN preprocesspostcommand)" = 0
    echo "PASS run $run in the isolated lab. No Azure, Edge WhatsApp or external send."
    exit 0
fi

run_edge
# Check the serialized CloudEvent independently, including field allowlists and known PNG hashes.
docker exec "$broker" redis-cli --json XRANGE dispatchpostcommand - + | jq -e --arg id "$run" '
    def photo($n; $digest):
        {container:"intelliman-media", contentType:"image/png", sha256:$digest,
         blobName:("poc/" + ($id | gsub("-";"")) + "/" + $n + "-" + $digest)};
    length == 1 and (.[0][1] as $fields |
        [range(0; $fields | length; 2) | select($fields[.] == "data") | $fields[. + 1]] |
        length == 1 and (.[0] | fromjson |
        .specversion == "1.0" and .topic == "dispatchpostcommand"
        and .source == "intelliman-edge-test" and .pubsubname == "intelliman-edge-test-bus"
        and (.id | length) > 0 and .id != $id and (.data.post.observedAt | type) == "string"
        and .data == {
            schemaVersion:1, jobId:$id, routeId:"test-only", configurationVersion:"poc-v1",
            destinations:[{destinationId:"no-send"}],
            post:{provider:"Facebook", sourceId:"100000000000000", providerPostId:"synthetic:post/1",
                  text:"F07 caption", permalink:"https://www.facebook.com/synthetic/posts/1",
                  createdAt:"2023-11-14T22:13:20+00:00", observedAt:.data.post.observedAt,
                  media:[photo("0";"b1ff9c8ea3a780bad09b346c423d2d0e46815926879b18e841d928376a946640"),
                         photo("1";"fce481932ea5d07a91c7991c09fdadb4bf78f9b4cc8f927188384231f9d12679")]}
        }))' >/dev/null
test "$(docker exec "$broker" redis-cli XLEN preprocesspostcommand)" = 0
echo "PASS run $run with two verified photo references and one direct CloudEvent. No Azure, provider or WhatsApp connection."
