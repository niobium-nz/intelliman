"""IM-111 (#17). Compare a PROD standby export with the worker inspected in TEST."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys

from azure_direct_preview import TEMPLATE
from azure_test import require
from check_worker_parameters import matches, unique

WORKER = "intelliman-direct.json"
IMAGE = "docker.io/niobiumnz/intelliman@sha256:"
REPO = "niobium-nz/intelliman"
EMPTY_ALIASES = {"type": "array", "items": {"type": "string"}, "allowedValues": [[]]}
DIRECT_FLAG = "'name', 'Intelliman__Direct__Enabled', 'value', 'true'"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def publication(data):
    record = json.loads(data, object_pairs_hook=unique)
    require(isinstance(record, dict) and set(record) == {"source", "run", "attempt", "image", "image_id"}
            and matches("[0-9a-f]{40}", record["source"])
            and all(type(record[key]) is int and record[key] > 0 for key in ("run", "attempt"))
            and matches(re.escape(IMAGE) + "[0-9a-f]{64}", record["image"])
            and matches("sha256:[0-9a-f]{64}", record["image_id"]), "Invalid release record.")
    return record


def compare(test_bytes, candidate_bytes, record):
    require(sha(test_bytes) == TEMPLATE[1], "Unexpected TEST worker.")
    expected = json.loads(test_bytes, object_pairs_hook=unique)
    candidate = json.loads(candidate_bytes, object_pairs_hook=unique)
    # Bicep recalculates its template hash for every different model. Compare
    # every other field, including the compiler version and the embedded guard.
    for model in (expected, candidate):
        require(matches("[0-9]{1,20}", model["metadata"]["_generator"].pop("templateHash")),
                "Invalid compiler metadata.")
    expected["variables"]["stage"] = "PROD"
    targets = expected["resources"]
    mount = targets["mount"]
    mount["name"] = mount["name"].replace("'im102-sender'", "'direct-sender-prod'")
    template = targets["sender"]["properties"]["template"]
    template["volumes"][0]["storageName"] = "direct-sender-prod"
    server, = [item for item in template["containers"] if item["name"] == "dispatcher"]
    require(server["env"].count(DIRECT_FLAG) == 1, "Unexpected TEST Direct setting.")
    server["env"] = server["env"].replace(DIRECT_FLAG, DIRECT_FLAG.replace("'true'", "'false'"))
    expected["parameters"]["destinationAliases"] = EMPTY_ALIASES
    digest = record["image"].removeprefix(IMAGE)
    expected["parameters"]["serverDigest"].update(defaultValue=digest, allowedValues=[digest])
    expected["parameters"]["mode"]["allowedValues"] = ["standby"]
    require(canonical(candidate) == canonical(expected), "Standby differs from the reviewed TEST worker.")


def receipt(data, record, revision, inspection, evidence):
    require(evidence in ("preview", "installed"), "Missing TEST inspection result.")
    value = {
        "testEvidence": evidence,
        "environment": "PROD", "mode": "standby", "release": record, "revision": revision,
        "inspectionRun": inspection, "testTemplateSha256": TEMPLATE[1],
        "standbyTemplateSha256": sha(data),
    }
    return (canonical(value) + "\n").encode("utf-8")


def package(destination, data, record, env):
    require(env["GITHUB_REPOSITORY"] == REPO and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and env["GITHUB_REF"] == "refs/heads/main" and env["GITHUB_REF_PROTECTED"] == "true"
            and env["GITHUB_RUN_ATTEMPT"] == "1" and env["OPERATION"] == "inspect-release"
            and env["CHECKED_IMAGE"] == record["image"] and matches("[0-9a-f]{40}", env["GITHUB_SHA"])
            and matches("[1-9][0-9]*", env["GITHUB_RUN_ID"]), "Expected a protected TEST release inspection.")
    # Write only the already compared bytes to a fresh directory. Never copy the
    # general models, source directory, input settings or deployment parameters.
    proof = receipt(data, record, env["GITHUB_SHA"], int(env["GITHUB_RUN_ID"]), env["TEST_EVIDENCE"])
    destination.mkdir(mode=0o700)
    (destination / WORKER).write_bytes(data)
    (destination / "candidate.json").write_bytes(proof)


def main(args):
    try:
        require(len(args) in (2, 3), "Supply TEST and standby directories and optionally a new package directory.")
        record = publication(Path(__file__).with_name("direct-release.json").read_bytes())
        data = (Path(args[1]) / WORKER).read_bytes()
        compare((Path(args[0]) / WORKER).read_bytes(), data, record)
        if len(args) == 3:
            package(Path(args[2]), data, record, os.environ)
        print("PASS - PROD standby matches the pinned TEST worker and permits only the reviewed image.")
        return 0
    except Exception:
        print("STOP - standby candidate verification failed. No release authorized.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
