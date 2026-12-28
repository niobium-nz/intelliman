"""Held narrow #178 boundary for loss of the fixture's own hosted process.

Wrap the existing synthetic store without altering its manifest, transport,
conditional cleanup, or originating-run reconciliation contract. The only
intentional exit is supplied by the protected fixture controller after a
complete, privately saved partial readback marker. No operation here proves
actual runner cancellation or representative deployed runtime acceptance.
"""
from edge_fixture import ETAG, fixture_body, validate
from prepared_routing import require

LOSS = "abrupt-after-readback"
LOSS_EXIT = 86


def loss_marker(run, source, body):
    return {**validate(body, run, source), "conditionalCreate": "Accepted",
            "exactFixtureReadback": True, "phase": "verified-readback",
            "terminalResult": False, "cleanupRequested": False,
            "providerCall": False, "runtimeStarted": False}


class LossBoundaryStore:
    """Reach a fixed boundary only for the first independently reopened create.

    The untouched run_fixture still owns its ordinary validation and cleanup.
    A failed read, ambiguous response, conflict, replacement, or failed marker
    cannot intentionally interrupt a later cleanup read. The caller's fixed
    boundary function must terminate its own fixture process, not another job.
    """
    def __init__(self, store, run, source, at_boundary):
        self.store = store
        self.run = run
        self.source = source
        self.expected = fixture_body(run, source)
        require(callable(at_boundary))
        self.at_boundary = at_boundary
        self.state = "initial"
        self.created_etag = None

    def read_fixture(self, run):
        require(run == self.run)
        if self.state == "initial":
            value = self.store.read_fixture(run)
            self.state = "absent" if value is None else "ordinary"
            return value
        if self.state == "first-post-create":
            # Spend the one boundary before reading. A failed call or later
            # cleanup observation cannot be mistaken for independent reopen.
            self.state = "ordinary"
            value = self.store.read_fixture(run)
            if (self.created_etag is not None and type(value) is tuple and len(value) == 2
                    and type(value[0]) is bytes and value[0] == self.expected
                    and type(value[1]) is str and value[1] == self.created_etag):
                self.at_boundary(loss_marker(run, self.source, value[0]))
                # Returning is never a successful deliberate process loss.
                raise RuntimeError("Synthetic fixture loss boundary did not terminate the process.")
            return value
        return self.store.read_fixture(run)

    def create_fixture(self, run, data):
        require(run == self.run and self.state == "absent" and type(data) is bytes and data == self.expected)
        self.state = "first-post-create"
        value = self.store.create_fixture(run, data)
        if (type(value) is tuple and len(value) == 2 and type(value[0]) is int and value[0] == 201
                and type(value[1]) is str and ETAG.fullmatch(value[1])):
            self.created_etag = value[1]
        return value

    def delete_fixture(self, run, etag):
        require(run == self.run)
        return self.store.delete_fixture(run, etag)
