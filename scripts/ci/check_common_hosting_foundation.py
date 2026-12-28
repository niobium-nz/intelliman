"""Check the unbound common hosting foundation and fictional parameter bindings offline."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

CONTRACT = Path(__file__).with_name("hosting-foundation-compiled-contract.json")
PARAM_SCHEMA = "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#"
TEMPLATE_NAME = "intelliman-hosting-foundation.bicep"
MANIFEST_SCOPE = "Common unbound hosting foundation: environment, Dispatcher identity and dedicated sender storage. Disabled by default. No apps or grants."


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate model property.")
        result[key] = value
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def check_template(model, *, contract=CONTRACT):
    check_compiled(model, read(contract))


def check_compiled(model, expected):
    # The actual pinned compiler version and complete unbound resource model
    # are part of the contract. Only its derived template hash can vary.
    normalized = deepcopy(model)
    try:
        generator = normalized["metadata"]["_generator"]
        stamp = generator.pop("templateHash")
        if not isinstance(stamp, str) or not re.fullmatch(r"[0-9]{1,20}", stamp):
            raise ValueError("Unexpected compiler hash.")
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Unexpected compiler metadata.") from error
    if canonical(normalized) != canonical(expected):
        raise ValueError("Compiled export differs from its reviewed inert contract.")


def fictional_values(stage):
    suffix = stage.lower()
    if stage not in ("TEST", "PROD"):
        raise ValueError("Unknown fictional owning label.")
    return {
        "provision": False,
        "location": "westus2",
        "managedEnvironmentName": f"fictional-{suffix}-environment",
        "dispatcherIdentityName": f"fictional-{suffix}-identity",
        "senderStorageAccountName": f"fictionalsend{suffix}",
        "senderShareName": f"sender-fixture-{suffix}",
        "senderMountName": f"sender-mount-{suffix}",
    }


def check_parameters(model, values):
    expected = {"$schema": PARAM_SCHEMA, "contentVersion": "1.0.0.0",
                "parameters": {name: {"value": value} for name, value in values.items()}}
    if canonical(model) != canonical(expected):
        raise ValueError("Fictional parameter binding or default-off state differs.")


def verify_exports(root, compiler, *, template_name, scope, contract, bindings):
    templates = []
    for stage in ("TEST", "PROD"):
        directory = root / stage
        manifest = read(directory / "model.json")
        expected_manifest = {"scope": scope, "environment": stage, "prefix": "fixture",
                             "azureLocation": "westus2", "templates": [template_name]}
        if canonical(manifest) != canonical(expected_manifest):
            raise ValueError("Common export manifest differs.")
        template = directory / template_name
        templates.append(template.read_bytes())
        check_template(read(template.with_suffix(".json")), contract=contract)
        values = bindings(stage)
        # Use the actual pinned local compiler on two equivalent synthetic
        # configurations; no ARM evaluation, service access, or deployment.
        with tempfile.TemporaryDirectory(prefix="binding-", dir=directory) as folder:
            target = Path(folder) / "fixture.bicepparam"
            lines = [f"using '../{template_name}'", ""]
            for name, value in values.items():
                if isinstance(value, dict):
                    # Only fixed fictional objects. Never interpolate private input.
                    encoded = canonical(value)
                    if any(marker in encoded for marker in ("'", "\\", "${")):
                        raise ValueError("Unexpected fictional binding literal.")
                    literal = f"json('{encoded}')"
                else:
                    literal = "false" if value is False else f"'{value}'"
                lines.append(f"param {name} = {literal}")
            target.write_text("\n".join(lines) + "\n", encoding="utf-8")
            completed = subprocess.run([str(compiler), "build-params", str(target), "--no-restore"],
                                       capture_output=True, check=False, timeout=60)
            if completed.returncode != 0:
                raise ValueError("Pinned compiler did not bind the fictional parameters.")
            check_parameters(read(target.with_suffix(".json")), values)
    if templates[0] != templates[1]:
        raise ValueError("Equivalent owning labels did not export byte-identical Bicep.")


def verify_pair(root, compiler):
    verify_exports(root, compiler, template_name=TEMPLATE_NAME, scope=MANIFEST_SCOPE,
                   contract=CONTRACT, bindings=fictional_values)
    print("PASS — same unbound hosting foundation and inert fictional bindings in both owning labels")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: check_common_hosting_foundation.py BICEP ABSOLUTE_EXPORT_ROOT")
    try:
        verify_pair(Path(sys.argv[2]).resolve(), Path(sys.argv[1]).resolve())
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit("Common hosting foundation verification failed.") from None
