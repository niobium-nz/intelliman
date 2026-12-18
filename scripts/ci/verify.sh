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
dotnet test --solution Intelliman.slnx --configuration Release --no-build \
    --report-trx --results-directory "$PWD/$results/trx"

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
if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    {
        printf '## Intelliman verification\n\nCommit `%s` · Tree `%s`\n\n' "$(git rev-parse HEAD)" "$(git rev-parse HEAD^{tree})"
        cat "$results/coverage.md"
    } >> "$GITHUB_STEP_SUMMARY"
fi
