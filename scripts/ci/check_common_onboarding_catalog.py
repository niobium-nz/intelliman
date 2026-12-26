"""Verify the same unbound catalog model and all four fictional parameter bindings."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from check_common_hosting_foundation import read, canonical, PARAM_SCHEMA

CONTRACT = Path(__file__).with_name("onboarding-catalog-compiled-contract.json")
TEMPLATE_NAME = "intelliman-onboarding-catalog.bicep"
MANIFEST_SCOPE = "Common unbound onboarding catalog: one role-specific table and its exact table-scoped grant. Disabled by default. No workload activation or account selection."


def check_template(model):
    normalized = deepcopy(model)
    try:
        generator = normalized["metadata"]["_generator"]
        stamp = generator.pop("templateHash")
        if not isinstance(stamp, str) or not re.fullmatch(r"[0-9]{1,20}", stamp):
            raise ValueError("Unexpected compiler hash.")
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Unexpected compiler metadata.") from error
    if canonical(normalized) != canonical(read(CONTRACT)):
        raise ValueError("Common catalog differs from its complete reviewed inert contract.")


def fictional_values(stage, workload):
    if stage not in ("TEST", "PROD") or workload not in ("reader", "sender"):
        raise ValueError("Unknown fictional owning profile.")
    suffix = stage.lower()
    return {
        "provision": False,
        "owningResourceGroupName": f"fictional-{suffix}-group",
        "owningResourceGroupLocation": "westus2",
        "storageAccountName": f"fictionalstate{suffix}",
        "onboardingIdentityName": f"fictional-{suffix}-{workload}-identity",
        "workload": workload,
    }


def check_parameters(model, values):
    expected = {"$schema": PARAM_SCHEMA, "contentVersion": "1.0.0.0",
                "parameters": {name: {"value": value} for name, value in values.items()}}
    if canonical(model) != canonical(expected):
        raise ValueError("Fictional binding or default-off state differs.")


def verify_pair(root, compiler):
    templates = []
    for stage in ("TEST", "PROD"):
        directory = root / stage
        expected = {"scope": MANIFEST_SCOPE, "environment": stage, "prefix": "fixture",
                    "azureLocation": "westus2", "templates": [TEMPLATE_NAME]}
        if canonical(read(directory / "model.json")) != canonical(expected):
            raise ValueError("Common catalog export manifest differs.")
        template = directory / TEMPLATE_NAME
        templates.append(template.read_bytes())
        check_template(read(template.with_suffix(".json")))
        for workload in ("reader", "sender"):
            values = fictional_values(stage, workload)
            with tempfile.TemporaryDirectory(prefix="binding-", dir=directory) as folder:
                target = Path(folder) / "fixture.bicepparam"
                lines = [f"using '../{TEMPLATE_NAME}'", ""]
                for name, value in values.items():
                    literal = "false" if value is False else f"'{value}'"
                    lines.append(f"param {name} = {literal}")
                target.write_text("\n".join(lines) + "\n", encoding="utf-8")
                completed = subprocess.run([str(compiler), "build-params", str(target), "--no-restore"],
                                           capture_output=True, check=False, timeout=60)
                if completed.returncode:
                    raise ValueError("Pinned compiler did not bind the fictional catalog.")
                check_parameters(read(target.with_suffix(".json")), values)
    if templates[0] != templates[1]:
        raise ValueError("Equivalent owning labels did not export byte-identical Bicep.")
    print("PASS — same unbound onboarding catalog and four inert fictional parameter bindings")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: check_common_onboarding_catalog.py BICEP ABSOLUTE_EXPORT_ROOT")
    try:
        verify_pair(Path(sys.argv[2]).resolve(), Path(sys.argv[1]).resolve())
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit("Common onboarding catalog verification failed.") from None
