"""IM-120 (#26), IM-111 (#185). Compare unbound, disabled Preprocessor exports offline."""
from pathlib import Path
import subprocess
import sys

from check_common_hosting_foundation import read, verify_exports
from preprocessor_host_model import EXACT_CONTRACT, check_common_preprocessor_model, host_context

TEMPLATE_NAME = "intelliman-preprocessor-host.bicep"
MANIFEST_SCOPE = ("Common unbound Preprocessor app, Dapr component, two tables and ten scoped assignments. "
                  "Provisioning and activation default to disabled.")


def fictional_values(stage):
    # No legacy TEST route generator or private parameter file. Explicitly keep
    # both gates closed and leave the provider and route fields at their defaults.
    if stage not in ("TEST", "PROD"):
        raise ValueError("Unknown fictional owning label.")
    label = "fixture" if stage == "TEST" else "sample"
    context = host_context(stage, {
        "deploymentLocation": "westus2",
        "preprocessorAppName": f"{label}-processor",
        "hostingEnvironmentName": f"{label}-hosting",
        "edgeStorageIdentityName": f"{label}-edge-storage",
        "edgePublisherIdentityName": f"{label}-edge-publisher",
        "dispatcherIdentityName": f"{label}-dispatcher",
        "preprocessorIdentityName": f"{label}-processor-identity",
        "storageAccountName": f"{label}storage",
        "serviceBusNamespaceName": f"{label}-namespace",
        "edgePublisherAppName": f"{label}-source",
        "edgePublisherComponentName": f"{label}-source-queues",
    })
    return {**context, "provision": False, "enableWorker": False,
            "serverImage": "example.invalid/intelliman@sha256:" + "a" * 64}


def verify_pair(root, compiler):
    verify_exports(root, compiler, template_name=TEMPLATE_NAME, scope=MANIFEST_SCOPE,
                   contract=EXACT_CONTRACT, bindings=fictional_values)
    for stage in ("TEST", "PROD"):
        check_common_preprocessor_model(read((root / stage / TEMPLATE_NAME).with_suffix(".json")))
    print("PASS — identical Preprocessor exports with two disabled fictional bindings. No deployment.")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: check_common_preprocessor_host.py BICEP ABSOLUTE_EXPORT_ROOT")
    try:
        verify_pair(Path(sys.argv[2]).resolve(), Path(sys.argv[1]).resolve())
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit("Common Preprocessor host verification failed.") from None
