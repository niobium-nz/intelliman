"""Summarize a private, already collected immutable-object retention inventory.

No cloud client, storage enumerator or deletion operation. A reported
unreferenced object is not approved for deletion.
"""
import json
import re
import sys

from check_lifecycle_receipt import count, exact, unique

MAX_INPUT = 8 * 1024 * 1024
FAMILIES = (
    "broker", "source", "publication", "preprocess", "target", "repair",
    "replay", "history", "notice", "evidence", "objects",
)
OPTIONAL = {"publication", "preprocess", "target", "repair", "replay", "history", "notice"}
KINDS = {"media", "payload", "evidence"}


def digest(value):
    if type(value) is not str or re.fullmatch(r"[a-f0-9]{64}", value) is None:
        raise ValueError("invalid opaque reference")
    return value


def references(value):
    if value is None:
        return None
    if type(value) is not list:
        raise ValueError("invalid references")
    result = {digest(item) for item in value}
    if len(result) != len(value):
        raise ValueError("duplicate references")
    return result


def summarize(inventory):
    exact(inventory, ("stopped", "coverage", "roots", "objects"))
    if inventory["stopped"] not in (True, False, None) or type(inventory["stopped"]) not in (bool, type(None)):
        raise ValueError("invalid stopped state")
    coverage = exact(inventory["coverage"], FAMILIES)
    for family, state in coverage.items():
        if state not in ("complete", "unavailable", "not_enabled") or (
            state == "not_enabled" and family not in OPTIONAL
        ):
            raise ValueError("invalid coverage")
    if type(inventory["roots"]) is not list or type(inventory["objects"]) is not list:
        raise ValueError("invalid inventory lists")

    holds = set()
    if inventory["stopped"] is not True:
        holds.add("not_verified_stopped")
    if "unavailable" in coverage.values():
        holds.add("incomplete_inventory")
    known_refs = set()
    unresolved = 0
    for root in inventory["roots"]:
        exact(root, ("family", "state", "refs"))
        if root["family"] not in FAMILIES or root["family"] == "objects" or coverage[root["family"]] == "not_enabled":
            raise ValueError("invalid root family")
        if root["state"] not in ("retained", "unresolved"):
            raise ValueError("invalid root state")
        unresolved += root["state"] == "unresolved"
        refs = references(root["refs"])
        if refs is None:
            holds.add("unknown_references")
        else:
            known_refs.update(refs)

    objects = {}
    for obj in inventory["objects"]:
        exact(obj, ("ref", "kind", "bytes", "refs"))
        key = digest(obj["ref"])
        if obj["kind"] not in KINDS or key in objects:
            raise ValueError("invalid or duplicate object")
        objects[key] = count(obj["bytes"])
        refs = references(obj["refs"])
        if refs is None:
            holds.add("unknown_references")
        else:
            # Even an unreferenced parent remains stored and references its
            # children. No graph pruning based on hypothetical deletions.
            known_refs.update(refs)

    if unresolved:
        holds.add("unresolved_work")
    if known_refs.difference(objects):
        holds.add("missing_referenced_objects")

    def measure(keys):
        return {"count": len(keys), "bytes": sum(objects[key] for key in keys)}

    return {
        "reported_inventory": measure(objects.keys()),
        "known_referenced": measure(known_refs.intersection(objects)),
        "unresolved_roots": unresolved,
        "review_only_unreferenced": None if holds else measure(objects.keys() - known_refs),
        "hold_reasons": sorted(holds),
        "deletions_authorized": 0,
    }


def main():
    try:
        data = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(data) > MAX_INPUT:
            raise ValueError("oversized inventory")
        result = summarize(json.loads(data, object_pairs_hook=unique))
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        print("Retention inventory refused.", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
