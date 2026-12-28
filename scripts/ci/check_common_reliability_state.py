"""IM-111 (#185). Verify the unbound recovery export against four historical TEST preparations."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from check_common_hosting_foundation import canonical, read, unique, verify_exports

CONTRACT = Path(__file__).with_name("reliability-state-compiled-contract.json")
TEMPLATE_NAME = "intelliman-recovery-state.bicep"
MANIFEST_SCOPE = ("Common unbound publication, replay, history and dashboard state with nine scoped assignments. "
                  "All four capabilities default to disabled.")

# Compiled SHA-256 receipts in docs/development/reliability-test-state-preparation.md.
HISTORICAL = {
    "PublicationRecoveryTestState.bicep": ("publicationEnabled",
        "710101fb9244e2e602adb368779a40d5fb10e000edb7c999cb4359a685a5a6eb"),
    "ReplayTestState.bicep": ("replayEnabled",
        "22a4270af33dd7099f03a7e25cdea8723d686261ceb0e323b1ff36c9583bb95e"),
    "HistoryRecoveryTestState.bicep": ("historyEnabled",
        "20fdb11ada2256efd90e0dea1f10d9d6bf56d40205108ebdc41072a559ea941f"),
    "DashboardTestAccess.bicep": ("dashboardEnabled",
        "88361a78851490eea2c5c4ca33a54edf497f61ad6dfeef47a322d4c4d410b5aa"),
}


def fictional_values(stage):
    if stage not in ("TEST", "PROD"):
        raise ValueError("Unknown recovery fixture.")
    suffix = stage.lower()
    return {
        "provisionPublication": False,
        "provisionReplay": False,
        "provisionHistory": False,
        "provisionDashboard": False,
        "owningResourceGroupId": f"/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/fictional-{suffix}-state",
        "owningResourceGroupLocation": "westus2",
        "storageAccountName": f"fictionalstate{suffix}",
        "edgeStorageIdentityName": f"fictional-{suffix}-edge-storage",
        "dispatcherIdentityName": f"fictional-{suffix}-dispatcher",
        "serviceBusNamespaceName": f"fictional-{suffix}-bus",
    }


def historical_resources(common, source, compiled):
    switch, digest = HISTORICAL[source]
    if hashlib.sha256(compiled).hexdigest() != digest:
        raise ValueError("Historical state template differs from its compiled receipt.")
    historical = json.loads(compiled, object_pairs_hook=unique)
    for role, definition in historical["variables"].items():
        name = "tableWriter" if role == "writer" else role
        if common["variables"].get(name) != definition:
            raise ValueError("Recovery role definition differs from the historical grant.")

    # Generalize only the authenticated old expressions. The new model must
    # actually use the parameters, even when a legacy literal would match TEST.
    resources = (canonical(historical["resources"])
                 .replace("'intellimanstdtest'", "parameters('storageAccountName')")
                 .replace("'intelliman-edge-storage-test-identity'", "parameters('edgeStorageIdentityName')")
                 .replace("'intelliman-dispatcher-test-identity'", "parameters('dispatcherIdentityName')")
                 .replace("'intelliman-sb-test'", "parameters('serviceBusNamespaceName')")
                 .replace("variables('writer')", "variables('tableWriter')"))
    return [dict(item, condition=f"[variables('{switch}')]") for item in json.loads(resources)]


def verify_pair(root, compiler):
    verify_exports(root, compiler, template_name=TEMPLATE_NAME, scope=MANIFEST_SCOPE,
                   contract=CONTRACT, bindings=fictional_values)
    common = read(CONTRACT)
    apphost = Path(__file__).resolve().parents[2] / "src/Intelliman.AppHost"
    expected = []
    for source in HISTORICAL:
        compiled = subprocess.run([str(compiler), "build", str(apphost / source), "--stdout", "--no-restore"],
                                  capture_output=True, check=True, timeout=60)
        expected.extend(historical_resources(common, source, compiled.stdout))
    if canonical(common["resources"]) != canonical(expected):
        raise ValueError("Recovery resources or scoped assignments differ from the four historical preparations.")
    print("PASS — identical recovery exports, two inert bindings, five tables and nine historical assignments")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: check_common_reliability_state.py BICEP ABSOLUTE_EXPORT_ROOT")
    try:
        verify_pair(Path(sys.argv[2]).resolve(), Path(sys.argv[1]).resolve())
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit("Common recovery state verification failed.") from None
