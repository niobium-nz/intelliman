"""IM-111 / #175. Local, read-only comparison of the pinned Server build inputs.

A match is not a publication receipt, authorization to use a digest, or proof
of installed state. Every caller must still check its own downstream evidence.
"""
from enum import Enum
import os
import re
import subprocess
import sys

# Keep the reviewed input boundary for catalog and ordinary releases alike.
# src/AGENTS.md sits outside all three Server project directories. The
# single-character glob keeps Git from also excluding a same-named subtree.
INPUTS = ("src", ":!src/Intelliman.AppHost", ":(top,exclude,glob)src/AGENTS.m[d]", ":(top,glob)*.props",
          ":(top,glob)*.targets", "NuGet.Config", "global.json", ".gitattributes")


class Result(Enum):
    MATCH = "match"
    STALE = "changed"
    UNKNOWN = "unconfirmed"


def compare(source, head):
    """Compare two exact commits. Any missing history, tool or read is unknown."""
    if not all(isinstance(ref, str) and re.fullmatch(r"[0-9a-f]{40}", ref)
               for ref in (source, head)):
        return Result.UNKNOWN

    def git(*args, inspect_type=False):
        return subprocess.run(["git", "--no-replace-objects", *args], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE if inspect_type else subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=20, check=False)

    try:
        for ref in (source, head):
            kind = git("cat-file", "-t", ref, inspect_type=True)
            if kind.returncode != 0 or kind.stdout != b"commit\n":
                return Result.UNKNOWN
        if git("merge-base", "--is-ancestor", source, head).returncode != 0:
            return Result.UNKNOWN
        code = git("diff", "--quiet", "--no-ext-diff", "--no-textconv", source, head, "--", *INPUTS).returncode
        return {0: Result.MATCH, 1: Result.STALE}.get(code, Result.UNKNOWN)
    except (OSError, subprocess.SubprocessError):
        return Result.UNKNOWN


def main(args):
    state = compare(*args) if len(args) == 2 else Result.UNKNOWN
    if state is Result.MATCH:
        print("Server build inputs match. Publication and deployment checks are still required.")
        return 0
    if state is Result.STALE:
        message = ("STOP: Server build inputs changed since the pinned release. Select a matching "
                   "checked publication or obtain authorization for a successor; use the independently "
                   "reviewed release-record PR before retrying preparation.")
    else:
        message = ("STOP: Cannot verify the pinned release against this checkout. Check the exact "
                   "source and full commit history before choosing or replacing any release.")
    # A fixed annotation is visible on the workflow summary; never print Git output or path names.
    print(("::error::" if os.environ.get("GITHUB_ACTIONS") == "true" else "") + message, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
