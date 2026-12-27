"""Compare the two dedicated issuer storage exports and bind inert fictional inputs."""
from pathlib import Path
import subprocess
import sys

from check_common_hosting_foundation import verify_exports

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


def verify_pair(root, compiler):
    verify_exports(root, compiler, template_name=TEMPLATE_NAME, scope=MANIFEST_SCOPE,
                   contract=CONTRACT, bindings=fictional_values)
    print("PASS — identical dedicated Edge issuer model and two inert fictional bindings")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: check_common_edge_issuer.py BICEP ABSOLUTE_EXPORT_ROOT")
    try:
        verify_pair(Path(sys.argv[2]).resolve(), Path(sys.argv[1]).resolve())
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit("Common Edge issuer verification failed.") from None
