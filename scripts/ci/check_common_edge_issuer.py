"""Compare the two dedicated issuer storage exports and bind inert fictional inputs."""
from copy import deepcopy
from pathlib import Path
import json
import re
import subprocess
import sys

from check_common_hosting_foundation import canonical, read, unique, verify_exports

CONTRACT = Path(__file__).with_name("edge-issuer-compiled-contract.json")
TEMPLATE_NAME = "intelliman-edge-issuer.bicep"
MANIFEST_SCOPE = "Common unbound Edge issuer metadata account and public document container. Disabled by default. No keys, trust or roles."


def fictional_values(stage):
    if stage not in ("TEST", "PROD"):
        raise ValueError("Unknown issuer namespace.")
    suffix = stage.lower()
    return {
        "provision": False,
        "owningResourceGroupId": f"/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/fictional-{suffix}-issuer",
        "owningResourceGroupLocation": "westus2",
        "issuerNamespace": suffix,
    }


def legacy_contract(stage):
    """Project the common contract to the existing historical issuer model.

    This is a fixed reviewed migration comparison, not a general ARM
    evaluator. Only the named legacy scope/location and stage-specific
    identity expressions may differ; every resource property, dependency,
    compiler/version, default-off condition and absence of extras stays exact.
    """
    if stage not in ("TEST", "PROD"):
        raise ValueError("Unknown legacy issuer stage.")
    label = stage.lower()
    model = deepcopy(read(CONTRACT))
    model["parameters"] = {"provision": model["parameters"]["provision"]}
    model["variables"] = {
        "enabled": ("[and(and(parameters('provision'), equals(toLower(resourceGroup().name), "
                    f"'rg-intelliman-{label}')), equals(resourceGroup().location, 'westus2'))]"),
        "accountName": f"[format('im{label[0]}edgeoidc{{0}}', uniqueString(resourceGroup().id))]",
    }
    account, container = model["resources"]
    account["location"] = "westus2"
    account["tags"]["purpose"] = f"intelliman-{label}-public-issuer-only"
    container["name"] = ("[format('{0}/{1}/{2}', variables('accountName'), 'default', "
                         f"'intelliman-edge-{label}')]")
    return model


def check_legacy_compatibility(model, stage):
    normalized = deepcopy(model)
    try:
        stamp = normalized["metadata"]["_generator"].pop("templateHash")
        if not isinstance(stamp, str) or not re.fullmatch(r"[0-9]{1,20}", stamp):
            raise ValueError("Unexpected legacy compiler hash.")
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Unexpected legacy compiler metadata.") from error
    if canonical(normalized) != canonical(legacy_contract(stage)):
        raise ValueError("Legacy issuer differs from the reviewed common migration contract.")


def verify_legacy_pair(compiler):
    sources = Path(__file__).resolve().parents[2] / "src" / "Intelliman.AppHost"
    for stage, name in (("TEST", "TestIssuer.bicep"), ("PROD", "ProdIssuer.bicep")):
        # Same checksum-pinned compiler as the new common exports. Fixed
        # historical sources; no Azure credentials, deployment or data access.
        completed = subprocess.run([str(compiler), "build", str(sources / name), "--stdout", "--no-restore"],
                                   capture_output=True, check=False, timeout=60)
        if completed.returncode != 0 or not 0 < len(completed.stdout) <= 64*1024:
            raise ValueError("Pinned compiler could not verify the legacy issuer.")
        check_legacy_compatibility(json.loads(completed.stdout, object_pairs_hook=unique), stage)


def verify_pair(root, compiler):
    verify_exports(root, compiler, template_name=TEMPLATE_NAME, scope=MANIFEST_SCOPE,
                   contract=CONTRACT, bindings=fictional_values)
    verify_legacy_pair(compiler)
    print("PASS — identical dedicated Edge issuer model, two inert fictional bindings and exact historical migration compatibility")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: check_common_edge_issuer.py BICEP ABSOLUTE_EXPORT_ROOT")
    try:
        verify_pair(Path(sys.argv[2]).resolve(), Path(sys.argv[1]).resolve())
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit("Common Edge issuer verification failed.") from None
