#!/usr/bin/env bash
# IM-111 (#17, #185). Both distributions must exercise the same offline exports.
set -euo pipefail
umask 077
compiler=${1:?Expected the pinned Bicep compiler}
root=${2:?Expected a fresh export root}
apphost=src/Intelliman.AppHost/bin/Release/net10.0/Intelliman.AppHost.dll

# Verify the pinned compiler and immutable production prerequisite models first.
bash scripts/ci/compile_prod.sh "$compiler" "$root"

export_model() {
  local directory=$1 stage=$2 prefix=$3 option=$4 file
  dotnet "$apphost" --export-azure-model "$directory" --environment "$stage" \
    --prefix "$prefix" --location westus2 "--include-$option"
  for file in "$directory"/*.bicep; do
    "$compiler" build "$file" --no-restore
  done
}

for stage in TEST PROD; do
  export_model "$root/$stage" "$stage" intelliman direct-worker
  node --check "$root/$stage/direct-guard.cjs"
  export_model "$root/access/$stage" "$stage" intelliman direct-access
done
python3 -B -E -s scripts/ci/check_access_model.py "$root/access"
export_model "$root/standby" PROD intelliman prod-standby
python3 -B -E -s scripts/ci/standby_candidate.py "$root/TEST" "$root/standby"
python3 -B -E -s scripts/ci/prod_standby.py check-candidate "$root/standby"
export_model "$root/pairing" PROD intelliman prod-pairing
python3 -I -B scripts/ci/check_direct_model.py "$root"
# The pinned PROD state export above has a separate TEST counterpart.
export_model "$root/direct-state-test" TEST intelliman direct-state
python3 -B -E -s scripts/ci/check_direct_parity.py "$root"

check_common_export() {
  local option=$1 checker=$2 stage
  for stage in TEST PROD; do
    export_model "$root/$option/$stage" "$stage" fixture "$option"
  done
  python3 -B -E -s "scripts/ci/check_common_$checker.py" "$compiler" "$root/$option"
}

check_common_export hosting-foundation hosting_foundation
check_common_export onboarding-catalog onboarding_catalog
check_common_export edge-issuer edge_issuer
check_common_export edge-trust edge_trust
check_common_export notice-control-state notice_control
check_common_export recovery-state reliability_state
check_common_export preprocessor-host preprocessor_host
