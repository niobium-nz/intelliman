#!/usr/bin/env bash
# IM-111 (#17). Export only the PROD Direct prerequisites from the reviewed AppHost.
set -euo pipefail
umask 077
compiler=${1:?Expected the pinned Linux Bicep binary}
root=${2:?Expected an empty destination for each export}
echo "0ab9de90c2493f206f8281bae74f9ee2d5ed3605548dab1adf41fef185e1f7c5  $compiler" | sha256sum --check
for group in direct-state edge-identities hosting; do
  directory="$root/$group"
  mkdir "$directory"
  option="$group"
  if [[ "$group" == hosting ]]; then option=prod-hosting; fi
  dotnet src/Intelliman.AppHost/bin/Release/net10.0/Intelliman.AppHost.dll \
    --export-azure-model "$directory" --environment PROD \
    --prefix intelliman --location westus2 "--include-$option"
  for file in "$directory"/intelliman-*.bicep; do
    "$compiler" build "$file" --no-restore
  done
done
python3 -B -E -s scripts/ci/prod_package.py "$root"
python3 -B -E -s scripts/ci/prod_foundation.py check "$root"
