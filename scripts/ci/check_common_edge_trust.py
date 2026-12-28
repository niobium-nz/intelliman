"""IM-111 (#17, #185). Compare two inert Edge trust exports and the historical identity bindings."""
import json
from pathlib import Path
import subprocess
import sys

from check_common_hosting_foundation import canonical, check_compiled, read, unique, verify_exports
from check_worker_parameters import PURPOSES, expected_trust

CONTRACT = Path(__file__).with_name("edge-trust-compiled-contract.json")
TEMPLATE_NAME = "intelliman-edge-trust.bicep"
MANIFEST_SCOPE = "Common unbound Edge trust for two existing identities. Disabled by default. No grants or workloads."


def fictional_values(stage):
    if stage not in ("TEST", "PROD"):
        raise ValueError("Unknown Edge identity namespace.")
    label = stage.lower()
    group = f"/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-intelliman-{label}"
    bindings = {purpose: {"issuer": f"https://{label}.example.invalid/edge",
                          "subject": f"fictional-{label}-{purpose}"} for purpose in PURPOSES}
    return {"provision": False, "owningResourceGroupId": group, "owningResourceGroupLocation": "westus2",
            "identityNamespace": label, "bindings": expected_trust(canonical(bindings))}


def legacy_contract(stage):
    """Project only the historical scope conditions, defaults and literal target names."""
    label = fictional_values(stage)["identityNamespace"]
    model = read(CONTRACT)
    params = model["parameters"]
    model["parameters"] = {"provision": params["provision"], "bindings": {**params["bindings"], "defaultValue": {}}}
    if stage == "TEST":
        del model["variables"]
    else:
        model["variables"] = {"enabled": ("[and(and(parameters('provision'), equals(toLower(resourceGroup().name), "
                                          "'rg-intelliman-prod')), equals(resourceGroup().location, 'westus2'))]")}
    for role, resource in zip(PURPOSES, model["resources"], strict=True):
        if stage == "TEST":
            resource["condition"] = "[parameters('provision')]"
        stem = f"intelliman-edge-{role}-{{0}}"
        parent = f"format('{stem}-identity', parameters('identityNamespace'))"
        child = f"format('{stem}', parameters('identityNamespace'))"
        if resource["name"] != f"[format('{{0}}/{{1}}', {parent}, {child})]":
            raise ValueError("Unexpected common identity name expression.")
        name = stem.format(label)
        resource["name"] = f"[format('{{0}}/{{1}}', '{name}-identity', '{name}')]"
    return model


def check_legacy(model, stage):
    check_compiled(model, legacy_contract(stage))


def verify_pair(root, compiler):
    verify_exports(root, compiler, template_name=TEMPLATE_NAME, scope=MANIFEST_SCOPE,
                   contract=CONTRACT, bindings=fictional_values)
    sources = Path(__file__).resolve().parents[2] / "src" / "Intelliman.AppHost"
    for stage, filename in (("TEST", "EdgeFederation.bicep"), ("PROD", "EdgeFederationProd.bicep")):
        result = subprocess.run([str(compiler), "build", str(sources / filename), "--stdout", "--no-restore"],
                                capture_output=True, timeout=60)
        if result.returncode or not 0 < len(result.stdout) <= 64*1024:
            raise ValueError("Historical federation could not be compiled.")
        check_legacy(json.loads(result.stdout, object_pairs_hook=unique), stage)
    print("PASS — identical Edge trust exports, two disabled fictional bindings and both legacy contracts")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: check_common_edge_trust.py BICEP ABSOLUTE_EXPORT_ROOT")
    try:
        verify_pair(Path(sys.argv[2]).resolve(), Path(sys.argv[1]).resolve())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        raise SystemExit("Common Edge trust verification failed.") from None
