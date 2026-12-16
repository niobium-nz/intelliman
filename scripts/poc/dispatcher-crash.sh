#!/usr/bin/env bash
# IM-102 #8. Unpaired job only. Supervise just this shell's own Dispatcher child.
set -euo pipefail
ulimit -c 0
control=/mnt/test-control
test -d "$control" && test ! -e /mnt/synthetic
export Intelliman__Environment=TEST Intelliman__Role=Dispatcher Intelliman__PipelineMode=Direct
export Intelliman__OperatorProbe__Enabled=true ASPNETCORE_URLS=http://127.0.0.1:8080
export Intelliman__Watchers__WhatsApp__Enabled=false Intelliman__Watchers__FacebookPage__Enabled=false
export DOTNET_EnableDiagnostics=0
random_key() { od -An -N32 -tx1 /dev/urandom | tr -d '[:space:]'; }
access=$(random_key)
waha=$(random_key)
[[ $access =~ ^[0-9a-f]{64}$ && $waha =~ ^[0-9a-f]{64}$ && $access != "$waha" ]]
# One reader in this two-container job. The FIFO is on EmptyDir. No credential file is written.
mkfifo -m 644 "$control/keys"
printf '%s\n%s\n' "$access" "$waha" > "$control/keys"
unlink "$control/keys"

worker=
launch_dispatcher() {
    Intelliman__OperatorProbe__AccessToken="$access" Intelliman__OperatorProbe__WahaKey="$waha" \
        dotnet /app/Intelliman.Server.dll </dev/null >/dev/null 2>&1 &
    worker=$!
}
stop_dispatcher() {
    if [[ -n $worker ]]; then
        kill -TERM "$worker" 2>/dev/null || true
        wait "$worker" || true
    fi
}
await_marker() {
    local deadline=$((SECONDS+250))
    until [[ -f "$control/$1" ]]; do
        kill -0 "$worker"
        ((SECONDS < deadline)) || exit 1
        sleep 0.25
    done
}
trap stop_dispatcher EXIT
launch_dispatcher
case "${INTELLIMAN_FILES_PHASE:?}" in
    holder)
        await_marker crash
        kill -KILL "$worker"
        status=0
        wait "$worker" 2>/dev/null || status=$?
        worker=
        test "$status" -eq 137
        : > "$control/exited"
        # Wait to restart until the peer has tested exclusion with C# down.
        deadline=$((SECONDS+180))
        until [[ -f "$control/restart" ]]; do
            ((SECONDS < deadline)) || exit 1
            sleep 0.25
        done
        launch_dispatcher
        ;;
    successor) ;;
    *) exit 1 ;;
esac
await_marker complete
kill -0 "$worker"
