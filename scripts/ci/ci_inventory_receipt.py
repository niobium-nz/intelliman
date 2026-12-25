"""Validate the exact successful GitHub verification run before a metadata-only TEST read."""
import json
import os
import re
import sys

REPOSITORY = "niobium-nz/intelliman"
VERIFY_PATH = ".github/workflows/verify.yml"
MAX_RESPONSE_BYTES = 1024 * 1024


def require(condition):
    if not condition:
        raise ValueError("Unmatched or stale verification receipt.")


def validate(receipt, *, repository, run, attempt, head, branch, trusted_main, current_main):
    """Return a normalized lane, never arbitrary branch names or run content."""
    require(repository == REPOSITORY)
    require(all(isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,17}", value)
                for value in (run, attempt)))
    require(all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value)
                for value in (head, trusted_main, current_main)))
    require(trusted_main == current_main)
    require(isinstance(branch, str))
    if branch == "main":
        require(head == trusted_main)
        lane = "main"
    else:
        require(branch.startswith("feature/") and len(branch) > len("feature/"))
        lane = "feature"

    require(isinstance(receipt, dict))
    for field in ("repository", "head_repository"):
        value = receipt.get(field)
        require(isinstance(value, dict) and value.get("full_name") == repository)
    for field, expected in (("id", run), ("run_attempt", attempt)):
        value = receipt.get(field)
        require(type(value) is int and str(value) == expected)
    require(receipt.get("path") == VERIFY_PATH
            and receipt.get("event") == "push"
            and receipt.get("head_branch") == branch
            and receipt.get("head_sha") == head
            and receipt.get("status") == "completed"
            and receipt.get("conclusion") == "success")
    return lane


def main():
    body = sys.stdin.buffer.read(MAX_RESPONSE_BYTES + 1)
    require(0 < len(body) <= MAX_RESPONSE_BYTES)
    values = {
        "repository": os.environ["GITHUB_REPOSITORY"],
        "run": os.environ["RUN"],
        "attempt": os.environ["ATTEMPT"],
        "head": os.environ["HEAD"],
        "branch": os.environ["HEAD_BRANCH"],
        "trusted_main": os.environ["GITHUB_SHA"],
        "current_main": os.environ["CURRENT_MAIN"],
    }
    lane = validate(json.loads(body), **values)
    # Only these two machine-validated values may reach GITHUB_OUTPUT.
    print(f"commit={values['head']}\nlane={lane}")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, UnicodeError):
        sys.exit("STOP - source CI receipt cannot authorize a current TEST inventory.")
