"""Pure exact read-only stopped TEST preview request shape, not execution.

Distinct from the existing future test-install-and-verify request. A
reviewed native preview entrance can never select a mutating operation.
This file has no token, network, filesystem/runtime caller or authority.
"""
import hashlib
import json

from stopped_test_promotion_intent import (
    REPO, PIN, MAX_FILE, SHA, DIGEST, IMAGE, INPUTS, FIELDS, canonical, unique, matches, parse_pin,
)

REQUEST = "scripts/ci/stopped-test-preview-request.json"
OPERATION = "preview-test"


def require(ok):
    if not ok:
        raise ValueError("Local stopped TEST preview request unconfirmed.")


def request_id(request):
    payload = {key: request[key] for key in sorted(FIELDS - {"requestId"})}
    return hashlib.sha256(b"intelliman/stopped-test-preview/v1\0" + REPO.encode("ascii")
                          + b"\0" + canonical(payload)).hexdigest()


def parse_request(raw):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_FILE)
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    require(isinstance(value, dict) and set(value) == FIELDS
            and type(value["schema"]) is int and value["schema"] == 1
            and value["targetEnvironment"] == "test" and value["operation"] == OPERATION
            and matches(SHA, value["sourceBeforeIntent"])
            and matches(DIGEST, value["catalogRecordSha256"])
            and matches(IMAGE, value["image"]) and matches(DIGEST, value["requestId"])
            and raw == canonical(value) and value["requestId"] == request_id(value))
    return value
