"""Verify pinned compiled common group-admin source against the exact contract.

The baseline is the independently matched, unbound ARM expressions from the
reviewed hosted compiler runs. It covers the complete parameter, variables,
resource, role/identity, secret-reference, and app/sidecar model; only compiler
metadata and the dynamically rebuilt verified public worker source are excluded.
No Azure what-if, environment value, credential or real provider input is read.
"""
import json
from pathlib import Path
import sys

EXPECTED = Path(__file__).with_name("group-admin-compiled-contract.json")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def compiled_contract(model, bundle_text):
    variables = dict(model["variables"])
    script = variables.pop("script")
    require(isinstance(script, str) and script == bundle_text,
            "compiled supervisor bundle differs from checked bundled source")
    # The pinned compiler generates ordinary ARM JSON. Any added top-level
    # template component (e.g. functions, nested definitions) or output is
    # a contract change, not an ignored normalization.
    return {"parameters": model["parameters"], "variables": variables,
            "resources": model["resources"], "outputs": model.get("outputs", {}),
            "otherTemplateKeys": sorted(set(model) - {"$schema", "contentVersion", "metadata",
                 "parameters", "variables", "resources", "outputs"})}


def check(model, bundle_text):
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    actual = compiled_contract(model, bundle_text)
    # Exact expression and collection equality, not substring membership.
    # This detects different scope/identity/permission, altered parameter
    # defaults, secret bindings, group references, mode, images, startup
    # command, mounts, and outputs even if the old literal still occurs.
    # Canonical JSON also preserves type distinctions Python equality alone
    # does not (e.g. true is not the expected one replica).
    def canonical(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    require(canonical(actual) == canonical(expected),
            "compiled common group-admin contract differs; review intended source and compiled changes")
    print("PASS exact common private group-admin ARM contract and bundled source; no Azure access")


if __name__ == "__main__":
    check(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")),
          Path(sys.argv[2]).read_text(encoding="utf-8"))
