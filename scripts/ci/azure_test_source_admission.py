"""Current protected TEST source admission, before obtaining any Azure token."""
import json
import os
import re
import subprocess
import sys


REPOSITORY = "niobium-nz/intelliman"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def protected_context(env=None):
    env = os.environ if env is None else env
    sha = env.get("GITHUB_SHA", "")
    require(env.get("GITHUB_REPOSITORY") == REPOSITORY
            and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("GITHUB_REF_PROTECTED") == "true"
            and not env.get("TEST_CANDIDATE_SHA")
            and re.fullmatch("[a-f0-9]{40}", sha),
            "TEST service operation requires protected main.")
    return sha


def verify_branch(sha, branch):
    require(isinstance(branch, dict) and branch.get("protected") is True
            and isinstance(branch.get("commit"), dict) and branch["commit"].get("sha") == sha,
            "The expected main commit or protection has changed.")


def verify_source(env, checkout_sha, read_branch):
    source = protected_context(env)
    require(env.get("GITHUB_EVENT_NAME") == "workflow_dispatch" and checkout_sha == source,
            "The expected TEST workflow checkout has changed.")
    verify_branch(source, read_branch())


def main():
    env = os.environ
    token = env.pop("GH_TOKEN", "")
    require(token, "Missing authenticated current branch read.")
    # Refuse invalid source context before launching either process.
    protected_context(env)
    checkout = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,
                              stdin=subprocess.DEVNULL, check=True, timeout=10).stdout.decode().strip()

    def read():
        value = subprocess.run(["gh", "api", "--method", "GET", f"repos/{REPOSITORY}/branches/main"],
                               capture_output=True, stdin=subprocess.DEVNULL, check=True, timeout=30,
                               env={"PATH": env["PATH"], "HOME": env["HOME"], "GH_TOKEN": token,
                                    "GH_PROMPT_DISABLED": "1"})
        return json.loads(value.stdout)

    verify_source(env, checkout, read)
    print("PASS - exact current protected source before TEST sign-in.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, TypeError, KeyError, OSError, subprocess.SubprocessError):
        sys.exit("STOP - current protected TEST source not verified. No Azure sign-in attempted.")
