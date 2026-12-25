#!/usr/bin/env bash
# Exact immutable public cache, one bounded retry total for transport failure.
# No alternate feed, no hash/signature retries and no credential access.
set -Eeuo pipefail
umask 077
stage=feed-arguments
failed(){ rc=$?; printf 'FAIL bootstrap stage=%s rc=%s\n' "$stage" "$rc" >&2; exit "$rc"; }
trap failed ERR
feed=$(realpath "${1:?fresh feed directory}"); manifest=$(realpath "${2:?exact public raw manifest}")
test -d "$feed"
test -z "$(find "$feed" -mindepth 1 -maxdepth 1 -print -quit)"
test "$(wc -l < "$manifest")" = 89
index=0; retry_used=0
while read -r sha path;do
 index=$((index+1));stage="package-manifest-${index}"
 [[ "$sha" =~ ^[0-9a-f]{64}$ && "$path" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]]
 file="${path##*/}";test ! -e "$feed/$file"
 stage="package-transport-${index}"
 url="https://api.nuget.org/v3-flatcontainer/${path#./}"
 if curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 30 "$url" -o "$feed/$file";then :
 else
  rc=$?
  case "$rc" in 7|18|28|35|56) ;; *) printf 'FAIL bootstrap stage=%s rc=%s\n' "$stage" "$rc" >&2;exit "$rc";; esac
  if (( retry_used ));then printf 'FAIL bootstrap stage=%s rc=%s\n' "$stage" "$rc" >&2;exit "$rc";fi
  retry_used=1; printf 'BOOT retry-fixture transient-public-transport index=%s rc=%s retry=1\n' "$index" "$rc"
  # Only this just-attempted nonce-local package path. Never remove another file.
  rm -f -- "$feed/$file"; sleep 1
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 30 "$url" -o "$feed/$file"
 fi
 stage="package-hash-${index}"
 (cd "$feed"; printf '%s  %s\n' "$sha" "$file" | sha256sum --check --strict --status)
done < "$manifest"
stage=feed-complete
test "$index" = 89
test "$(find "$feed" -maxdepth 1 -type f | wc -l)" = 89
printf 'BOOT retry-fixture public-feed-complete packages=89 retryUsed=%s\n' "$retry_used"
