"""Immutable private Edge handoff bundle and bounded native Blob custody.

The selected revision/release is verified by the producing protected workflow.
Only the resulting private per-profile payloads reach the owning container; a
public receipt contains no profile ID, source/group address, key or payload.
The native host must use an independently authenticated expected bundle digest.
"""
import hashlib
import json
from email.utils import formatdate
import http.client
import re

from edge_handoff import IMAGE, compact, project, reopen
from prepared_routing import identity, require, unique

CONTAINER = "routing-edge-handoffs"
MAX_BUNDLE = 512 * 1024


def key(stage, revision, image):
    require(stage in ("TEST", "PROD") and identity(revision) == revision
            and isinstance(image, str) and IMAGE.fullmatch(image))
    # Both components are fixed-format opaque identities, never a caller path.
    return "/" + CONTAINER + "/" + revision + "/" + image.rsplit(":", 1)[1] + ".json"


def checksum(body):
    require(isinstance(body, bytes) and 0 < len(body) <= MAX_BUNDLE)
    return hashlib.sha256(b"intelliman/edge-bundle/v1\n" + body).hexdigest()


def create(verified, image):
    profiles = project(verified, image)
    bundle = {"schema": 1, "environment": verified["environment"], "routingRevision": verified["revision"],
              "serverImage": image, "profiles": [{"id": item["id"], "sha256": item["sha256"],
              "payload": item["payload"].decode("ascii")} for item in profiles]}
    body = compact(bundle)
    verify(body, stage=bundle["environment"], revision=bundle["routingRevision"], image=image,
           expected_digest=checksum(body))
    return body


def verify(body, *, stage, revision, image, expected_digest):
    key(stage, revision, image)
    require(isinstance(expected_digest, str) and re.fullmatch(r"[a-f0-9]{64}", expected_digest)
            and checksum(body) == expected_digest)
    item = json.loads(body, object_pairs_hook=unique)
    require(isinstance(item, dict) and compact(item) == body and
            set(item) == {"schema", "environment", "routingRevision", "serverImage", "profiles"}
            and type(item["schema"]) is int and item["schema"] == 1
            and (item["environment"], item["routingRevision"], item["serverImage"]) == (stage, revision, image)
            and isinstance(item["profiles"], list) and bool(item["profiles"]))
    ids = set()
    for profile in item["profiles"]:
        require(isinstance(profile, dict) and set(profile) == {"id", "sha256", "payload"}
                and isinstance(profile["id"], str) and profile["id"] not in ids
                and isinstance(profile["payload"], str))
        reopen(profile["payload"].encode("ascii"), stage=stage, revision=revision, image=image,
               profile_id=profile["id"], expected_digest=profile["sha256"])
        ids.add(profile["id"])
    return item["profiles"]


def receipt(body, *, stage, revision, image, stored):
    digest = checksum(body)
    profiles = verify(body, stage=stage, revision=revision, image=image, expected_digest=digest)
    require(type(stored) is bool)
    return {"environment": stage, "routingRevision": revision, "serverImage": image,
            "handoffDigest": digest, "profileCount": len(profiles), "privateHandoffVerified": stored,
            "nativeStagingVerified": False, "activated": False}


def read_blob(response):
    """Return exact bytes or a typed missing object. Never infer from a prefix."""
    require(type(response.status) is int and response.status in (200, 404)
            and not response.headers.defects
            and all(response.getheader(name) is None for name in (
                "Content-Range", "Content-Encoding", "Transfer-Encoding", "Trailer")))
    code = response.getheader("x-ms-error-code")
    # For a missing object, require Azure's explicit header and complete
    # framing too. Discard the bounded error body without decoding it.
    missing = response.status == 404
    require(code == ("BlobNotFound" if missing else None))
    raw = response.read(MAX_BUNDLE + 1)
    require(isinstance(raw, bytes) and len(raw) <= MAX_BUNDLE
            and response.getheader("Content-Length") == str(len(raw)))
    if missing:
        return None
    checksum(raw)
    return raw


class Store:
    """Storage-audience token only; no shared key, SAS or credential output."""

    def __init__(self, stage, token, connect=http.client.HTTPSConnection):
        require(stage in ("TEST", "PROD") and isinstance(token, str) and bool(token))
        self.stage = stage
        self.token = token
        self.host = "intellimanstd" + stage.lower() + ".blob.core.windows.net"
        self.connect = connect

    def get(self, revision, image):
        connection = self.connect(self.host, timeout=30)
        try:
            connection.request("GET", key(self.stage, revision, image), headers=self.headers())
            with connection.getresponse() as response:
                return read_blob(response)
        finally:
            connection.close()

    def headers(self):
        return {"Authorization": "Bearer " + self.token, "x-ms-version": "2021-12-02",
                "x-ms-date": formatdate(usegmt=True)}

    def create_once(self, revision, image, body):
        # PUT never overwrites an existing path. A lost/duplicate response is
        # reconciled by independent GET; the same invocation never retries.
        headers = {**self.headers(), "x-ms-blob-type": "BlockBlob", "If-None-Match": "*",
                   "Content-Type": "application/json", "Content-Length": str(len(body))}
        checksum(body)
        connection = self.connect(self.host, timeout=30)
        try:
            connection.request("PUT", key(self.stage, revision, image), body=body, headers=headers)
            with connection.getresponse() as response:
                require(response.status in (201, 409, 412))
        finally:
            connection.close()

    def stage_bundle(self, revision, image, body):
        digest = checksum(body)
        verify(body, stage=self.stage, revision=revision, image=image, expected_digest=digest)
        current = self.get(revision, image)
        if current is not None:
            require(current == body)
            return False
        try:
            self.create_once(revision, image, body)
        except (OSError, http.client.HTTPException):
            # Do not repeat an uncertain request; read independent exact bytes.
            pass
        observed = self.get(revision, image)
        require(observed == body)
        verify(observed, stage=self.stage, revision=revision, image=image, expected_digest=digest)
        return True
