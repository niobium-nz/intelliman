"""IM-112 (#18). Only emit known milestones from the isolated guest."""
import sys


EXPECTED = (
    b"PASS Edge SDK used each TEST assertion and scope once against the isolated identity fixture",
    b"PASS Edge storage check verified two tables and media, preserved conflicts and left no records",
    b"PASS Reader process exited after emission and storage readback",
    b"PASS Pages process exited after emission and storage readback",
    b"PASS all Edge processes stopped, three distinct CloudEvents waiting, no subscriber",
    b"PASS HTTP guard rejected unauthenticated access and accepted eight simulated posts",
    b"PASS eight simulated calls across two destinations with exact text, photos and first-image captions",
    b"PASS first Dispatcher and guard exited, ownership released and synthetic session unchanged",
    b"PASS restarted Pages advanced stored progress, skipped the known album and queued one fresh photo",
    b"PASS new Dispatcher claimed the same session and sent only the fresh photo to both simulated destinations",
    b"PASS zero pending commands, zero lag and no preprocessing",
)
STAGES = (
    b"setup", b"Edge sign-in", b"Edge storage", b"ephemeral Redis", b"Edge publisher", b"Reader", b"Pages", b"broker snapshot",
    b"Dispatcher startup", b"Dispatcher subscription", b"receipts and broker settlement",
    b"sender shutdown", b"Pages restart",
)


def report(status, output):
    # Ignore container progress. A guest cannot add arbitrary text to the job log.
    lines = tuple(line for line in output.splitlines() if line.startswith((b"PASS", b"FAIL")))
    if status != "0" or lines != EXPECTED:
        for stage in STAGES:
            if b"FAIL " + stage in lines:
                raise SystemExit("Relay failed at " + stage.decode("ascii") + ".")
        raise SystemExit("Incomplete or unexpected relay result.")
    print(b"\n".join(EXPECTED).decode("ascii"))


if __name__ == "__main__":
    report(sys.argv[1], sys.stdin.buffer.read())
