"""Independently reconstruct the installed operator bundle from immutable source.

The historical bundler is authenticated, not imported or executed. Only an
explicitly reviewed deterministic operator recipe and its three fixed module
blobs are accepted. Normalize text exactly as Path.read_text on the hosted
UTF-8 Python runner, then hash the original wrapper and module bytes.
"""
from base64 import b64decode
from hashlib import sha1, sha256
import re

RECIPE = "scripts/ci/bundle_catalog_runtime.py"
# Both actual installed operator workflow sources (184dbad TEST and 198ff955
# PROD) contain this exact recipe. Any future recipe change requires explicit
# reviewed reconstruction support and the actual local bundle equality test.
OPERATOR_RECIPE_BLOBS = {"b03c86424f285b04dde49cc9e5910d588b2b4020"}
ENTRY = "./catalog-operator-runtime.cjs"
MODULES = (("./catalog-claim.cjs", "scripts/direct/catalog-claim.cjs"),
           ("./catalog-pause-observer.cjs", "scripts/direct/catalog-pause-observer.cjs"),
           (ENTRY, "scripts/direct/catalog-operator-runtime.cjs"))


def require(condition):
    if not condition:
        raise ValueError("Immutable hosted operator vendor bundle provenance not verified.")


def git_digest(body):
    return sha1(b"blob " + str(len(body)).encode("ascii") + b"\0" + body).hexdigest()


def verified_blob(source, path, fetch):
    require(isinstance(source,str) and re.fullmatch(r"[a-f0-9]{40}",source))
    file = fetch(f"contents/{path}?ref={source}")
    require(isinstance(file,dict) and file.get("path") == path and file.get("type") == "file"
            and file.get("encoding") == "base64" and type(file.get("size")) is int
            and 0 < file["size"] <= 256 * 1024 and isinstance(file.get("sha"),str)
            and re.fullmatch(r"[a-f0-9]{40}",file["sha"]) and isinstance(file.get("content"),str)
            and len(file["content"]) <= 400 * 1024)
    try:
        body = b64decode("".join(file["content"].splitlines()),validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("Immutable hosted operator vendor blob malformed.") from exc
    require(len(body) == file["size"] and git_digest(body) == file["sha"])
    return body


def verified_vendor_sha256(source, fetch):
    require(git_digest(verified_blob(source, RECIPE, fetch)) in OPERATOR_RECIPE_BLOBS)
    # This is the reviewed b03c864 operator-specific recipe. The source text
    # is hashed as data and never evaluated or executed by this verifier.
    bodies = ["'use strict';", "const modules = new Map();", "const cache = new Map();"]
    for name,path in MODULES:
        raw = verified_blob(source,path,fetch)
        text = raw.decode("utf-8").replace("\r\n","\n").replace("\r","\n")
        bodies += [f"modules.set({name!r}, (module, require) => {{", text, "});"]
    bodies += [f"const entry = {{exports: {{}}}}; cache.set({ENTRY!r}, entry);",
               "const load = name => { if (!modules.has(name)) return require(name);",
               "  if (!cache.has(name)) { const m = {exports: {}}; cache.set(name, m); modules.get(name)(m, load); }",
               "  return cache.get(name).exports; }; load.main = entry;",
               f"modules.get({ENTRY!r})(entry, load);"]
    return sha256(("\n".join(bodies)+"\n").encode("utf-8")).hexdigest()
