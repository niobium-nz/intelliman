"""TEST-only synthetic private Blob custody fixture (#178).

Uses a dedicated fixture prefix in the existing handoff container. No real
route, saved account, provider, queue, or runtime start. Every request is
bounded; only the exact freshly verified fixture can be conditionally deleted.
"""
import http.client
import json
import re

from edge_control import MAX, Mailbox, object_bytes
from edge_handoff import compact
from edge_handoff_store import create, verify, checksum
from prepared_routing import reopen, require
from test_prepared_routing import Fixture

IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "f" * 64
NUM = re.compile(r"[1-9][0-9]{0,17}")
SHA = re.compile(r"[a-f0-9]{40}")
ETAG = re.compile(r'"[A-Za-z0-9]+"')


def fixture_path(run, attempt):
    require(isinstance(run, str) and NUM.fullmatch(run) and attempt == "1")
    return "/routing-edge-handoffs/test-fixtures/" + run + "-1.json"


def _complete_body(response):
    # A bounded HTTPResponse.read(n) may quietly return a truncated prefix.
    require(not response.headers.defects and all(response.getheader(name) is None for name in (
        "Content-Range", "Content-Encoding", "Transfer-Encoding", "Trailer")))
    body = response.read(MAX + 1)
    require(isinstance(body, bytes) and len(body) <= MAX
            and response.getheader("Content-Length") == str(len(body)))
    return body


class FixtureStore(Mailbox):
    def __init__(self, token, connect=http.client.HTTPSConnection):
        super().__init__("TEST", token, connect=connect)

    def read_fixture(self, run):
        connection = self.connect(self.host, timeout=20)
        try:
            connection.request("GET", fixture_path(run, "1"), headers=self.headers())
            with connection.getresponse() as response:
                require(response.status in (200, 404))
                body = _complete_body(response)
                code = response.getheader("x-ms-error-code")
                if response.status == 404:
                    require(code == "BlobNotFound")
                    return None
                etag = response.getheader("ETag")
                require(code is None and body and isinstance(etag, str) and ETAG.fullmatch(etag))
                return body, etag
        finally:
            connection.close()

    def create_fixture(self, run, data):
        object_bytes(data)
        headers = {**self.headers(), "If-None-Match": "*", "x-ms-blob-type": "BlockBlob",
                   "Content-Type": "application/json", "Content-Length": str(len(data))}
        connection = self.connect(self.host, timeout=20)
        response = None
        try:
            try:
                connection.request("PUT", fixture_path(run, "1"), body=data, headers=headers)
                response = connection.getresponse()
                with response:
                    require(response.status == 201 and response.getheader("x-ms-error-code") is None)
                    etag = response.getheader("ETag")
                    require(isinstance(etag, str) and ETAG.fullmatch(etag) and _complete_body(response) == b"")
                    return response.status, etag
            finally:
                connection.close()
        except (OSError, http.client.HTTPException):
            # If teardown fails after any response, hold for independent
            # inspection. Never turn a conflict or observed ETag into an
            # unversioned cleanup on the lost-response path.
            if response is not None:
                raise ValueError("Fixture creation response could not be finalized.") from None
            raise

    def delete_fixture(self, run, etag):
        require(isinstance(etag, str) and ETAG.fullmatch(etag))
        connection = self.connect(self.host, timeout=20)
        try:
            connection.request("DELETE", fixture_path(run, "1"), headers={
                **self.headers(), "If-Match": etag, "Content-Length": "0"})
            with connection.getresponse() as response:
                require(response.status in (202, 404, 412))
                if response.status == 202:
                    require(response.getheader("x-ms-error-code") is None and _complete_body(response) == b"")
                return response.status
        finally:
            connection.close()


def fixture_body(run, source):
    require(NUM.fullmatch(run) and isinstance(source, str) and SHA.fullmatch(source))
    fictional = Fixture("TEST")
    body = create(reopen(fictional.read, "TEST", fictional.rev), IMAGE)
    manifest = json.loads(body)
    envelope = compact({"schema": 1, "fixture": "edge-handoff-storage", "run": run,
                        "source": source, "revision": fictional.rev, "digest": checksum(body), "manifest": manifest})
    return envelope


def validate(body, run, source):
    expected = fixture_body(run, source)
    require(isinstance(body, bytes) and body == expected)
    obj = json.loads(body)
    profiles = verify(compact(obj["manifest"]), stage="TEST", revision=obj["revision"],
                      image=IMAGE, expected_digest=obj["digest"])
    require(len(profiles) == 2)
    return {"run": run, "source": source, "synthetic": True, "profiles": len(profiles), "digest": obj["digest"]}


class PlannedInterruption(Exception):
    """The fixed TEST fixture interrupts after verified creation, not a real instrumented runtime."""


def _conditional_cleanup(store, run, etag):
    """Keep the conditional request outcome separate from the subsequent observation."""
    try:
        status = store.delete_fixture(run, etag)
    except InterruptedError:
        raise
    except (OSError, http.client.HTTPException):
        outcome = "Unconfirmed"
    else:
        outcomes = {202: "Accepted", 404: "NotFound", 412: "PreconditionFailed"}
        require(type(status) is int and status in outcomes)
        outcome = outcomes[status]
    # Even acceptance cannot establish absence. Never retry or delete a replacement.
    require(store.read_fixture(run) is None)
    return outcome


def run_fixture(store, run, source, *, interrupt_after_readback=False):
    require(type(interrupt_after_readback) is bool)
    data = fixture_body(run, source)
    require(store.read_fixture(run) is None)
    complete = False
    result = None
    check_cleanup = False
    unread = object()
    reopened = unread
    cleanup = "AlreadyAbsent"
    created_etag = None
    try:
        try:
            try:
                response = store.create_fixture(run, data)
            except InterruptedError:
                check_cleanup = True
                raise
            except (OSError, http.client.HTTPException):
                # One attempted conditional creation, independent readback only.
                check_cleanup = True
            else:
                # A known conflict never admits cleanup of the other writer's
                # object, even if it contains this exact synthetic manifest.
                status, created_etag = response
                require(type(status) is int and status == 201 and isinstance(created_etag, str)
                        and ETAG.fullmatch(created_etag))
                check_cleanup = True
            reopened = store.read_fixture(run)
            require(reopened is not None and reopened[0] == data)
            require(created_etag is None or reopened[1] == created_etag)
            result = validate(reopened[0], run, source)
            if interrupt_after_readback:
                # Exercise the same finally/conditional cleanup boundary with
                # a deterministic synthetic abort after actual custody.
                raise PlannedInterruption()
            complete = True
        finally:
            if check_cleanup:
                actual = store.read_fixture(run)
                if actual is not None:
                    # A different version is a different object, even with identical bytes.
                    # Cancellation may interrupt creation before any independent read.
                    require(reopened is unread or actual == reopened)
                    require(created_etag is None or actual[1] == created_etag)
                    require(actual[0] == data)
                    validate(actual[0], run, source)
                    cleanup = _conditional_cleanup(store, run, actual[1])
    except PlannedInterruption:
        require(interrupt_after_readback and result is not None and store.read_fixture(run) is None)
        result["plannedInterruptionAfterReadback"] = True
    else:
        require(complete and result is not None)
    return {**result, "conditionalCreate": "Accepted" if created_etag is not None else "Unconfirmed",
            "exactFixtureReadback": True, "conditionalDelete": cleanup, "finalAbsent": True,
            "providerCall": False, "runtimeStarted": False}


def reconcile_fixture(store, run, source, *, apply):
    """Only after the caller verifies the exact terminal originating workflow."""
    require(type(apply) is bool)
    existing = store.read_fixture(run)
    cleanup = "AlreadyAbsent" if apply else "NotRequested"
    if existing is not None:
        validate(existing[0], run, source)
        if apply:
            cleanup = _conditional_cleanup(store, run, existing[1])
    return {"run":run,"source":source,"synthetic":True,"retainedFixtureVerified":existing is not None,
            "conditionalDelete":cleanup,"reconciled":cleanup == "Accepted","finalAbsent":existing is None or apply,
            "providerCall":False,"runtimeStarted":False}
