"""Verify pinned compiled common group-admin source against the exact contract.

The baseline is the independently matched, unbound ARM expressions from the
reviewed hosted compiler runs. It covers the complete parameter, variables,
resource, role/identity, secret-reference, and app/sidecar model and compiler
envelope; only the derived template hash and the separately verified public
worker bundle are excluded.
No Azure what-if, environment value, credential or real provider input is read.
"""
from copy import deepcopy
import json
from pathlib import Path
import re
import sys

EXPECTED = Path(__file__).with_name("group-admin-compiled-contract.json")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate compiler contract property")
        result[key] = value
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def compiled_contract(model, bundle_text):
    # Preserve the exact generated ARM envelope and all keys. Only the
    # derived compiler hash can change when the verified bundle changes.
    normalized = deepcopy(model)
    try:
        generator = normalized["metadata"]["_generator"]
        stamp = generator.pop("templateHash")
        require(isinstance(stamp, str) and re.fullmatch(r"[0-9]{1,20}", stamp),
                "unexpected compiler hash")
        script = normalized["variables"].pop("script")
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("incomplete compiler contract") from error
    require(isinstance(script, str) and script == bundle_text,
            "compiled supervisor bundle differs from checked bundled source")
    return normalized


def check(model, bundle_text):
    expected = read(EXPECTED)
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
    check(read(Path(sys.argv[1])),
          Path(sys.argv[2]).read_text(encoding="utf-8"))
