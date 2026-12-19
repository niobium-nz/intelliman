"""IM-111 (#17). Verify the standalone TEST trust model without operator input."""
import json
from pathlib import Path
import sys

import azure_direct_access as access
from azure_test import require, template

TEST = ("edge-federation", "305037b2f7ad11b81aa06022af3d051b70bd41960a6b7fe906d0cec1695dcb88")
TYPE = access.edge.TYPE + "/federatedIdentityCredentials"


def check(model):
    require(model["parameters"] == {
        "provision": {"type": "bool", "defaultValue": False},
        "bindings": {"type": "secureObject", "defaultValue": {}},
    } and not model.get("outputs") and not model.get("variables"), "Unexpected federation parameters.")
    expected = []
    for purpose, parent in zip(access.PURPOSES, access.edge.NAMES, strict=True):
        name = parent.removesuffix("-identity")
        expected.append({
            "condition": "[parameters('provision')]",
            "type": TYPE, "apiVersion": access.edge.VERSION,
            "name": f"[format('{{0}}/{{1}}', '{parent}', '{name}')]",
            "properties": {
                "audiences": [access.AUDIENCE],
                "issuer": f"[parameters('bindings').{purpose}.issuer]",
                "subject": f"[parameters('bindings').{purpose}.subject]",
            },
        })
    require(model["resources"] == expected, "Unexpected federation targets or values.")


if __name__ == "__main__":
    path = template(Path(sys.argv[1]), TEST)
    check(json.loads(Path(path).read_bytes()))
    print("PASS - TEST federation has two disabled Edge bindings with a secure parameter.")
