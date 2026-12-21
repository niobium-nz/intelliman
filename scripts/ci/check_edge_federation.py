"""IM-111 (#17). Check the TEST Edge bindings privately. No issuer or token calls."""
import os
import sys

import azure_direct_access as access
import azure_test as host
from azure_test import require


def compare(expected):
    scope = host.checked_scope()
    records = access.identity_records(scope)
    rows = records.bindings
    checks = access.assignments(scope, records.owners)
    require(host.checked_scope() == scope and access.identity_records(scope) == records,
            "TEST identity inventory changed.")
    for purpose in access.PURPOSES:
        if not rows[purpose]:
            status = "ABSENT"
        elif len(rows[purpose]) != 1:
            status = "MULTIPLE"
        elif not expected:
            status = "UNVERIFIED"
        elif access.matches_binding(rows[purpose], expected[purpose]):
            status = "MATCH"
        else:
            status = "MISMATCH"
        print(status, "Edge", purpose)
    print("UNEXPECTED" if rows["dispatcher"] else "NONE", "Dispatcher external bindings")
    grants = access.grants(scope)
    matched = sum(checks[g.label] for g in grants.values())
    print(f"Required assignments present {matched} of {len(grants)}")
    print("Named role scopes", "MATCH" if checks[access.RESTRICTED] else "REVIEW")
    print("Unexpected queue data access", "NONE" if checks[access.QUEUE_POLICY] else "REVIEW")
    print("Management metadata only. No sign-in or cutover verified.")
    return (bool(expected) and not rows["dispatcher"] and all(checks.values())
            and all(access.matches_binding(rows[p], expected[p]) for p in access.PURPOSES))


def main(args, stream):
    # The operator command reads only stdin. Do not pass an inherited GitHub
    # setting into Azure CLI subprocesses, even for inventory without a file.
    os.environ.pop("EDGE_FEDERATION", None)
    try:
        require(args in (["inventory"], ["validate"], ["compare"]), "Unexpected arguments.")
        expected = {}
        if args != ["inventory"]:
            require(not stream.isatty(), "Read settings from private standard input.")
            expected = access.expected_trust(stream.read().decode("utf-8"))
            require(expected, "Missing private input.")
        if args == ["validate"]:
            print("Valid Edge binding format. Identity and issuer ownership remain unverified.")
            return 0
        matched = compare(expected)
        return 0 if args == ["inventory"] or matched else 1
    except Exception:
        # Never include an exception, a provider response or any part of the input.
        print("STOP - Edge binding check inconclusive. Check the input and TEST context privately.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin.buffer))
