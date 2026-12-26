"""Immutable checked-image source discriminates onboarding metadata schema.

Never infer schema from mutable tags, app configuration, a branch name, or a
failed API read. Historical checked sources have no marker; a complete exact
source directory listing proves absence. Current/future sources use an exact
marker committed with the runtime and exercised by the checked image smoke.
"""
from base64 import b64decode
from hashlib import sha1
import re

LEGACY = "legacy-stage-v1"
COMMON = "common-v2"
MARKER = "scripts/ci/onboarding-runtime-schema.json"
DIRECTORY = "scripts/ci"
PREFIX = "Intelliman__WhatsAppOnboarding__"


def require(condition):
    if not condition:
        raise ValueError("Immutable onboarding runtime metadata schema unconfirmed.")


def configuration_prefix(schema, scope):
    require(schema in (LEGACY, COMMON) and scope in ("TEST", "PROD"))
    return PREFIX if schema == COMMON else PREFIX + scope.title() + "__"


def source_schema(source, fetch):
    require(isinstance(source, str) and re.fullmatch(r"[a-f0-9]{40}", source))
    directory = fetch(f"contents/{DIRECTORY}?ref={source}")
    # GitHub contents directory API is bounded to 1,000 entries. Never infer
    # absence from a potentially truncated or malformed listing.
    require(isinstance(directory, list) and 0 < len(directory) < 1000)
    names = set()
    selected = None
    anchor = False
    for item in directory:
        require(isinstance(item, dict) and isinstance(item.get("name"), str)
                and re.fullmatch(r"[A-Za-z0-9_.-]+", item["name"])
                and item["name"] not in names and item.get("path") == DIRECTORY + "/" + item["name"]
                and item.get("type") in ("file", "dir", "symlink", "submodule")
                and isinstance(item.get("sha"), str) and re.fullmatch(r"[a-f0-9]{40}", item["sha"]))
        names.add(item["name"])
        if item["name"] == "check_image.sh":
            anchor = item["type"] == "file"
        if item["path"] == MARKER:
            selected = item
    # Structural anchor for the same release's exact checked runtime, not an
    # arbitrary directory. The authenticated immutable source is a prerequisite
    # of the existing publish/installer provenance checks at the caller.
    require(anchor)
    if selected is None:
        return LEGACY
    require(selected["type"] == "file" and type(selected.get("size")) is int and 0 < selected["size"] <= 100)
    file = fetch(f"contents/{MARKER}?ref={source}")
    require(isinstance(file, dict) and file.get("type") == "file" and file.get("path") == MARKER
            and file.get("sha") == selected["sha"] and file.get("size") == selected["size"]
            and file.get("encoding") == "base64" and isinstance(file.get("content"), str)
            and len(file["content"]) <= 200)
    try:
        data = b64decode("".join(file["content"].splitlines()), validate=True)
    except Exception as exc:
        raise ValueError("Immutable onboarding runtime schema marker malformed.") from exc
    require(len(data) == selected["size"]
            and sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest() == selected["sha"])
    # Canonical exact marker prevents extra policy keys and duplicate fields.
    require(data == b'{"schema":"common-v2"}\n')
    return COMMON
