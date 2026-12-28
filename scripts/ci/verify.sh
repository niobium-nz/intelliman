#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
mkdir -p artifacts/verification
results=$(mktemp -d artifacts/verification/run.XXXXXXXX)
git rev-parse HEAD HEAD^{tree} | tee "$results/revision.txt"
dotnet --version
aspire --version
dotnet restore Intelliman.slnx --locked-mode
dotnet build Intelliman.slnx --configuration Release --no-restore
# Exercise the normal hosted notice timer once in each build graph. The
# subsequent coverage pass uses the same scenario with an accelerated timer.
INTELLIMAN_NOTICE_REAL_CLOCK=1 dotnet test --solution Intelliman.slnx --configuration Release --no-build \
    --report-trx --results-directory "$PWD/$results/trx"
python3 -B scripts/ci/check_runtime_fixtures.py "$results/trx" | tee "$results/runtime-fixtures.md"

# Merge the native reports so shared application lines count only once.
# Bash 3.2 on macOS treats an empty array as unbound under nounset.
# Start with no merge arguments, then pass the preceding suite's report.
set --
for suite in Core Server AppHost; do
    target="tests/Intelliman.$suite.Tests/bin/Release/net10.0/Intelliman.$suite.Tests.dll"
    coverlet "$target" --target dotnet --targetargs "$target" \
        --include '[Intelliman.Contracts]*' --include '[Intelliman.Core]*' \
        --include '[Intelliman.Server]*' --include '[Intelliman.AppHost]*' \
        --exclude-by-file '**/obj/**' --format json --format cobertura \
        --output "$results/$suite/" "$@"
    set -- --merge-with "$results/$suite/coverage.json"
done
python3 scripts/ci/coverage_gate.py "$results/AppHost/coverage.cobertura.xml" | tee "$results/coverage.md"
# Test the standalone Edge evidence reader after normal coverage. No Azure login,
# watcher, broker, or real account is used by this filtered test class.
reader_workspace=$(mktemp -d "${TMPDIR:-/tmp}/intelli-reader-readback.XXXXXXXX")
trap 'rm -rf -- "$reader_workspace"' EXIT
reader_probe=scripts/direct/edge/storage/Intelliman.EdgeStorageCheck.csproj
reader_tests=tests/Intelliman.Server.Tests/Intelliman.Server.Tests.csproj
dotnet restore "$reader_probe" --locked-mode --artifacts-path "$reader_workspace"
dotnet build "$reader_probe" -c Release --no-restore --artifacts-path "$reader_workspace"
reader_assembly="$reader_workspace/bin/Intelliman.EdgeStorageCheck/release/Intelliman.EdgeStorageCheck.dll"
dotnet restore "$reader_tests" --locked-mode --artifacts-path "$reader_workspace"
dotnet build "$reader_tests" -c Release --no-restore --artifacts-path "$reader_workspace" \
    -p:DirectRelayLab=true -p:StorageCheckAssembly="$reader_assembly"
dotnet "$reader_workspace/bin/Intelliman.Server.Tests/release/Intelliman.Server.Tests.dll" \
    --filter 'FullyQualifiedName~ReaderReadbackChecks' --minimum-expected-tests 13 \
    --report-trx --results-directory "$reader_workspace/trx"
python3 -B scripts/ci/check_runtime_fixtures.py --reader "$reader_workspace/trx" | tee "$results/reader-fixtures.md"

if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    {
        printf '## Intelliman verification\n\nCommit `%s` · Tree `%s`\n\n' "$(git rev-parse HEAD)" "$(git rev-parse HEAD^{tree})"
        cat "$results/coverage.md"
        printf '\n'
        cat "$results/runtime-fixtures.md"
        printf '\n'
        cat "$results/reader-fixtures.md"
    } >> "$GITHUB_STEP_SUMMARY"
fi
