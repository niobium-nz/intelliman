"""IM-111 (#185). Compare common state exports and the two historical TEST preparations offline."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from check_common_hosting_foundation import canonical, read, unique, verify_exports

CONTRACT = Path(__file__).with_name("notice-control-state-compiled-contract.json")
TEMPLATE_NAME = "intelliman-notice-control-state.bicep"
MANIFEST_SCOPE = ("Common unbound notice and recovery control tables with three table-scoped assignments. "
                  "Both tables default to disabled.")

# Compiled SHA-256 receipts in docs/development/reliability-test-state-preparation.md.
HISTORICAL = {
    "SessionNoticeTestState.bicep": ("noticesEnabled", "writer",
        "cfc6953623ebb73691c2ec068493155760176e7a1f56c143097352a9301cf772"),
    "RecoveryControlTestState.bicep": ("controlEnabled", "tableWriter",
        "bfbc1c8eaed7a92764ef3702c0aadfad8d283bd077f95fec4acf3853f339653d"),
}


def fictional_values(stage):
    if stage not in ("TEST", "PROD"):
        raise ValueError("Unknown state fixture.")
    suffix = stage.lower()
    return {
        "provisionNotices": False,
        "provisionControl": False,
        "owningResourceGroupId": f"/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/fictional-{suffix}-state",
        "owningResourceGroupLocation": "westus2",
        "storageAccountName": f"fictionalstate{suffix}",
        "edgeStorageIdentityName": f"fictional-{suffix}-edge-storage",
        "dispatcherIdentityName": f"fictional-{suffix}-dispatcher",
    }


def check_preparation(common, source, compiled):
    """Bind the reviewed expressions to the exact old names for comparison only."""
    switch, role, digest = HISTORICAL[source]
    if hashlib.sha256(compiled).hexdigest() != digest:
        raise ValueError("Historical state template differs from its compiled receipt.")
    historical = json.loads(compiled, object_pairs_hook=unique)
    # Each historical deployment was a separate, unconditional resource set.
    # Preserve every grant's GUID formula, principal, table scope and dependency.
    selected = [{key: value for key, value in item.items() if key != "condition"}
                for item in common["resources"] if item["condition"] == f"[variables('{switch}')]"]
    expected = (canonical(selected)
                .replace("parameters('storageAccountName')", "'intellimanstdtest'")
                .replace("parameters('edgeStorageIdentityName')", "'intelliman-edge-storage-test-identity'")
                .replace("parameters('dispatcherIdentityName')", "'intelliman-dispatcher-test-identity'")
                .replace("variables('writer')", f"variables('{role}')"))
    if (historical["variables"] != {role: common["variables"]["writer"]}
            or canonical(historical["resources"]) != expected):
        raise ValueError("Common state differs from the historical table or assignment model.")


def verify_pair(root, compiler):
    verify_exports(root, compiler, template_name=TEMPLATE_NAME, scope=MANIFEST_SCOPE,
                   contract=CONTRACT, bindings=fictional_values)
    common = read(CONTRACT)
    apphost = Path(__file__).resolve().parents[2] / "src/Intelliman.AppHost"
    for source in HISTORICAL:
        compiled = subprocess.run([str(compiler), "build", str(apphost / source), "--stdout", "--no-restore"],
                                  capture_output=True, check=True, timeout=60)
        check_preparation(common, source, compiled.stdout)
    print("PASS — identical notice and control exports, two inert bindings and both historical grant models")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: check_common_notice_control.py BICEP ABSOLUTE_EXPORT_ROOT")
    try:
        verify_pair(Path(sys.argv[2]).resolve(), Path(sys.argv[1]).resolve())
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit("Common notice and control state verification failed.") from None
