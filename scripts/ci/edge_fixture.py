"""TEST-only synthetic private Blob custody fixture (#178).

Uses a dedicated fixture prefix in the existing handoff container. No real
route, saved account, provider, queue, or runtime start. Every request is
bounded; only the exact freshly verified fixture can be conditionally deleted.
"""
import http.client
import json
import re

from edge_control import Mailbox
from edge_handoff import compact
from edge_handoff_store import create, verify, checksum
from prepared_routing import reopen, require
from test_prepared_routing import Fixture

IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "f" * 64
NUM = re.compile(r"[1-9][0-9]{0,17}")
SHA = re.compile(r"[a-f0-9]{40}")


def fixture_path(run, attempt):
    require(isinstance(run, str) and NUM.fullmatch(run) and attempt == "1")
    return "/routing-edge-handoffs/test-fixtures/" + run + "-1.json"


class FixtureStore(Mailbox):
    def __init__(self, token, connect=http.client.HTTPSConnection):
        super().__init__("TEST", token, connect=connect)

    def read_fixture(self, run):
        return self.get_blob(fixture_path(run, "1"))

    def create_fixture(self, run, data):
        self.put_blob(fixture_path(run, "1"), data, None)

    def delete_fixture(self, run, etag):
        require(isinstance(etag, str) and re.fullmatch(r'"[A-Za-z0-9]+"', etag))
        connection = self.connect(self.host, timeout=20)
        try:
            connection.request("DELETE", fixture_path(run, "1"), headers={
                **self.headers(), "If-Match": etag, "Content-Length": "0"})
            with connection.getresponse() as response:
                require(response.status in (202, 404, 412))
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


def run_fixture(store, run, source, *, interrupt_after_readback=False):
    require(type(interrupt_after_readback) is bool)
    data = fixture_body(run, source)
    require(store.read_fixture(run) is None)
    complete = False
    result = None
    attempted = False
    try:
        try:
            attempted = True
            try:
                store.create_fixture(run, data)
            except InterruptedError:
                raise
            except (OSError, http.client.HTTPException):
                # One attempted conditional creation, independent readback only.
                pass
            actual = store.read_fixture(run)
            require(actual is not None and actual[0] == data)
            result = validate(actual[0], run, source)
            if interrupt_after_readback:
                # Exercise the same finally/conditional cleanup boundary with
                # a deterministic synthetic abort after actual custody.
                raise PlannedInterruption()
            complete = True
        finally:
            if attempted:
                actual = store.read_fixture(run)
                if actual is not None:
                    # Unknown/foreign content is never deleted, even on failure.
                    require(actual[0] == data)
                    validate(actual[0], run, source)
                    try:
                        store.delete_fixture(run, actual[1])
                    except InterruptedError:
                        raise
                    except (OSError, http.client.HTTPException):
                        pass
                    require(store.read_fixture(run) is None)
    except PlannedInterruption:
        require(interrupt_after_readback and result is not None and store.read_fixture(run) is None)
        return {**result, "plannedInterruptionAfterReadback": True, "createdReopenedAndDeleted": True,
                "finalAbsent": True, "providerCall": False, "runtimeStarted": False}
    require(complete and result is not None)
    return {**result, "createdReopenedAndDeleted": True, "finalAbsent": True,
            "providerCall": False, "runtimeStarted": False}


def reconcile_fixture(store, run, source, *, apply):
    """Only after the caller verifies the exact terminal originating workflow."""
    require(type(apply) is bool)
    existing = store.read_fixture(run)
    if existing is not None:
        validate(existing[0], run, source)
        if apply:
            try:
                store.delete_fixture(run, existing[1])
            except InterruptedError:
                raise
            except (OSError, http.client.HTTPException):
                pass
            require(store.read_fixture(run) is None)
    return {"run":run,"source":source,"synthetic":True,"retainedFixtureVerified":existing is not None,
            "reconciled":bool(existing and apply),"finalAbsent":existing is None or apply,
            "providerCall":False,"runtimeStarted":False}
