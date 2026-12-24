#!/usr/bin/env bash
# Pure local shell fixture: force an early UTC activation and replace sleep
# with a recorder. No SDK, token, Dapr, Curl or Git is permitted.
set -euo pipefail
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
cat > "$d/date" <<'DATE'
#!/bin/bash
if [[ "$*" == *"-d"* ]]; then echo 1800000000; else echo 1799998800; fi
DATE
cat > "$d/sleep" <<'SLEEP'
#!/bin/bash
test "$*" = 600
printf '%s\n' 'PASS bounded inert sleep 600s; no active code'
SLEEP
for n in dotnet git curl; do
 printf '%s\n' '#!/bin/bash' 'exit 97' > "$d/$n"
done
chmod 700 "$d/"*
set +e
out=$(env -u IDENTITY_ENDPOINT -u IDENTITY_HEADER PATH="$d:$PATH" bash "$(dirname "$0")/startup.sh" '{}' empty fake fake fake --run 2026-12-24T19:00:00Z)
status=$?
set -e
test "$status" = 0
grep -Fx 'Fixture initialization is inert before selected UTC window; no SDK/Dapr/token or data operation.' <<< "$out"
grep -Fx 'PASS bounded inert sleep 600s; no active code' <<< "$out"
