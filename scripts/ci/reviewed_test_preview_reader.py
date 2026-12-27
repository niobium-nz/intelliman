"""Credential-free intent entrance and injectable read-only proof transport.

There is intentionally no workflow, CLI, token lookup, actual HTTP
connection factory or dispatch caller. Synthetic fixtures inject a fictional
connection. A separately reviewed native caller would need to authenticate
the protected runner/event, supply the sanctioned token and TLS factory,
and independently reopen all actual evidence inside the execution boundary.
"""
import hashlib
import http.client
import json
import re
import subprocess

from intent_native_metadata_smoke import repository, actor, exact_id
from native_intent_metadata_smoke import (
    API_HOST, API_VERSION, PR_API_VERSION, MAX_JSON, bounded_body, response_headers,
    storage_destination, git_read,
)
from stopped_test_preview_intent import (
    REQUEST, PIN, SHA, DIGEST, matches, parse_request, parse_pin,
    INPUTS, unique,
)
from reviewed_test_preview_metadata import (
    REPO, REPO_ID, AUTHOR, AUTHOR_ID, REVIEWER, WORKFLOW, VERIFY_ID, WORKFLOW_ID,
    VERIFY, positive_id, request_blob, check_metadata, rehearse,
)

WORKFLOW_REF = REPO + "/" + WORKFLOW + "@refs/heads/main"
MAX_GIT_DIFF = 64 * 1024
MAX_ARTIFACT = 32 * 1024
THREAD_QUERY = """query($number:Int!) {
  repository(owner:"niobium-nz",name:"intelliman") {
    databaseId nameWithOwner
    pullRequest(number:$number) {
      id number merged mergeCommit { oid }
      reviewThreads(first:100) { totalCount pageInfo { hasNextPage } nodes { id isResolved } }
    }
  }
}"""


class Stop(ValueError):
    """Fixed refusal, never echo raw workflow/event/API/credential data."""


def require(ok):
    if not ok:
        raise Stop("Stopped TEST preview entrance or metadata transport unconfirmed.")


def ident(value):
    try:
        return positive_id(value)
    except ValueError:
        raise Stop("Stopped TEST preview entrance or metadata transport unconfirmed.") from None


def context(env, event):
    # No inherited token or service/client is consulted. This checks the
    # supplied runner-context shape; a future native entrypoint must itself
    # be independently reviewed and check actual native run metadata.
    source = env.get("GITHUB_SHA")
    run = env.get("GITHUB_RUN_ID")
    require(env.get("GITHUB_ACTIONS") == "true" and env.get("RUNNER_KIND") == "github-hosted"
            and env.get("GITHUB_REPOSITORY") == REPO and env.get("GITHUB_REPOSITORY_ID") == str(REPO_ID)
            and env.get("GITHUB_EVENT_NAME") == "workflow_run" and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("GITHUB_REF_PROTECTED") == "true" and env.get("GITHUB_RUN_ATTEMPT") == "1"
            and env.get("GITHUB_WORKFLOW_REF") == WORKFLOW_REF and matches(SHA, source)
            and env.get("GITHUB_WORKFLOW_SHA") == source and isinstance(run, str)
            and re.fullmatch(r"[1-9][0-9]{0,17}", run))
    require(isinstance(event, dict) and event.get("action") == "completed"
            and repository(event.get("repository"))
            and exact_id(event["workflow"].get("id"), VERIFY_ID)
            and event["workflow"].get("path") == VERIFY)
    ci = event["workflow_run"]
    origin = ident(ci["id"])
    require(origin != int(run) and ci.get("event") == "push" and ci.get("head_branch") == "main"
            and ci.get("head_sha") == source and ci.get("path") == VERIFY
            and exact_id(ci.get("workflow_id"), VERIFY_ID) and exact_id(ci.get("run_attempt"), 1)
            and ci.get("status") == "completed" and ci.get("conclusion") == "success"
            and repository(ci.get("repository")) and repository(ci.get("head_repository")))
    return {"source": source, "parentRun": int(run), "originCI": origin}


def commit_header(source, read):
    require(matches(SHA, source) and read("cat-file", "-t", source, limit=16) == b"commit\n")
    raw = read("cat-file", "-p", source, limit=64*1024)
    lines = raw.split(b"\n\n", 1)[0].splitlines()
    require(bool(lines) and re.fullmatch(rb"tree [a-f0-9]{40}", lines[0]))
    parents = [x[7:].decode("ascii") for x in lines[1:] if x.startswith(b"parent ")]
    require(all(matches(SHA, p) for p in parents))
    return lines[0][5:].decode("ascii"), parents


def regular(source, path, read):
    require(path in (REQUEST, PIN) and matches(SHA, source))
    row = read("ls-tree", "-z", source, "--", path, limit=256)
    m = re.fullmatch(rb"100644 blob ([a-f0-9]{40})\t" + re.escape(path.encode("ascii")) + rb"\0", row)
    require(m is not None)
    blob = m[1].decode("ascii")
    raw = read("cat-file", "blob", blob, limit=2048)
    require(0 < len(raw) <= 2048 and request_blob(raw) == blob)
    return raw


def local_entrance(env, event, read=git_read):
    """Before token handling: no-op only verified non-request source delta."""
    try:
        ctx = context(env, event)
        source = ctx["source"]
        require(read("rev-parse", "HEAD", limit=41) == source.encode("ascii") + b"\n"
                and read("rev-parse", "--is-shallow-repository", limit=8) == b"false\n")
        tree, parents = commit_header(source, read)
        # A non-squash or unknown history is not an admissible intent. Do
        # not infer absence from unavailable Git diff; ordinary valid
        # single-parent source pushes without the exact path are no-ops.
        require(len(parents) == 1)
        base = parents[0]
        commit_header(base, read)
        diff = read("diff-tree", "-r", "--no-commit-id", "--no-renames", "--no-ext-diff",
                    "--no-textconv", "--ignore-submodules=none", "--name-only", "-z",
                    base, source, limit=MAX_GIT_DIFF)
        require(diff == b"" or diff.endswith(b"\0"))
        paths = diff[:-1].split(b"\0") if diff else []
        require(len(set(paths)) == len(paths) and all(paths))
        if REQUEST.encode("ascii") not in paths:
            return {"schema": 1, "classification": "non-request-local-no-op",
                    "tokenNeeded": False, "nativeEvidenceVerified": False, "dispatchAuthorized": False}
        require(paths == [REQUEST.encode("ascii")])
        raw = regular(source, REQUEST, read)
        request = parse_request(raw)
        pin = regular(source, PIN, read)
        require(regular(base, PIN, read) == pin)
        record = parse_pin(pin)
        require(request["sourceBeforeIntent"] == base and request["image"] == record["image"]
                and request["catalogRecordSha256"] == hashlib.sha256(pin).hexdigest())
        commit_header(record["source"], read)
        require(read("merge-base", "--is-ancestor", record["source"], base, limit=0) == b"")
        require(read("diff", "--quiet", "--no-ext-diff", "--no-textconv", "--ignore-submodules=none",
                     record["source"], source, "--", *INPUTS, limit=0) == b"")
        return {"schema": 1, "classification": "candidate-local-entrance-only", **ctx,
                "base": base, "tree": tree, "requestSha256": hashlib.sha256(raw).hexdigest(),
                "requestId": request["requestId"], "requestBlob": request_blob(raw),
                "tokenNeeded": True, "nativeEvidenceVerified": False, "dispatchAuthorized": False}
    except (ValueError, TypeError, KeyError, AttributeError, RuntimeError, OSError, RecursionError, IndexError, subprocess.SubprocessError):
        raise Stop("Stopped TEST preview entrance or metadata transport unconfirmed.") from None


def exact_reviewed_shape(entrance, reviewed_head, read=git_read):
    """Reopen actual local immutable history after unique native PR discovery.

    This remains local-source-shape-only: no native proof or authority is
    established just by calling it with a claimed reviewed head.
    """
    try:
        require(isinstance(entrance, dict) and entrance.get("classification") == "candidate-local-entrance-only"
                and entrance.get("nativeEvidenceVerified") is False and entrance.get("dispatchAuthorized") is False
                and entrance.get("tokenNeeded") is True and matches(SHA, reviewed_head))
        source, base, tree = entrance["source"], entrance["base"], entrance["tree"]
        require(all(matches(SHA, v) for v in (source, base, tree))
                and len({source, base, reviewed_head}) == 3
                and read("rev-parse", "HEAD", limit=41) == source.encode("ascii")+b"\n"
                and read("rev-parse", "--is-shallow-repository", limit=8) == b"false\n")
        require(commit_header(source, read) == (tree, [base]))
        reviewed_tree, _ = commit_header(reviewed_head, read)
        require(reviewed_tree == tree and read("merge-base", "--all", base, reviewed_head, limit=41)
                == base.encode("ascii")+b"\n")
        diff = read("diff-tree", "-r", "--no-commit-id", "--no-renames", "--no-ext-diff",
                    "--no-textconv", "--ignore-submodules=none", "--name-only", "-z",
                    base, source, limit=MAX_GIT_DIFF)
        require(diff == REQUEST.encode("ascii")+b"\0")
        raw = regular(source, REQUEST, read)
        pin = regular(source, PIN, read)
        require(regular(base, PIN, read) == pin and request_blob(raw) == entrance["requestBlob"])
        request = parse_request(raw)
        record = parse_pin(pin)
        require(request["sourceBeforeIntent"] == base and request["image"] == record["image"]
                and request["catalogRecordSha256"] == hashlib.sha256(pin).hexdigest()
                and request["requestId"] == entrance["requestId"]
                and hashlib.sha256(raw).hexdigest() == entrance["requestSha256"])
        commit_header(record["source"], read)
        require(read("merge-base", "--is-ancestor", record["source"], base, limit=0) == b"")
        require(read("diff", "--quiet", "--no-ext-diff", "--no-textconv", "--ignore-submodules=none",
                     record["source"], source, "--", *INPUTS, limit=0) == b"")
        return {"schema": 1, "classification": "local-preview-source-shape-only",
                "merged": source, "base": base, "reviewedHeadClaim": reviewed_head, "tree": tree,
                "requestId": request["requestId"], "requestSha256": entrance["requestSha256"],
                "catalogRecordSha256": request["catalogRecordSha256"], "image": request["image"],
                "operation": request["operation"], "targetEnvironment": "test",
                "dispatchAuthorized": False, "nativeEvidenceVerified": False, "installedStateVerified": False}
    except (ValueError, TypeError, KeyError, AttributeError, RuntimeError, OSError, RecursionError, subprocess.SubprocessError):
        raise Stop("Stopped TEST preview entrance or metadata transport unconfirmed.") from None


class InjectedReadOnly:
    """Methods generate only exact typed same-repo GET and fixed GraphQL reads.

    The injected connection factory in this source rehearsal must be
    supplied explicitly. Fixtures provide a fully fictional connection,
    no external HTTP. A future reviewed native entrypoint must use only
    verified HTTPS with the sanctioned native token and no redirects
    beyond the one token-free artifact storage hop.
    """
    def __init__(self, entrance, token, connect):
        require(isinstance(entrance, dict) and set(entrance) == {"schema", "classification", "source",
                "parentRun", "originCI", "base", "tree", "requestSha256", "requestId", "requestBlob",
                "tokenNeeded", "nativeEvidenceVerified", "dispatchAuthorized"}
                and type(entrance["schema"]) is int and entrance["schema"] == 1
                and entrance["classification"] == "candidate-local-entrance-only"
                and entrance["dispatchAuthorized"] is False and entrance["nativeEvidenceVerified"] is False
                and entrance["tokenNeeded"] is True and all(matches(SHA, entrance[k]) for k in
                    ("source", "base", "tree", "requestBlob"))
                and all(matches(DIGEST, entrance[k]) for k in ("requestSha256", "requestId"))
                and entrance["source"] != entrance["base"] and callable(connect)
                and isinstance(token, str) and 0 < len(token) <= 2048
                and all(0x21 <= ord(c) <= 0x7e for c in token))
        self.source = entrance["source"]
        self.base = entrance["base"]
        self.tree = entrance["tree"]
        self.request_sha = entrance["requestSha256"]
        self.request_id = entrance["requestId"]
        self.request_blob = entrance["requestBlob"]
        self.parent = ident(entrance["parentRun"])
        self.origin = ident(entrance["originCI"])
        require(self.parent != self.origin)
        self.token = token
        self.connect = connect
        self.pr = self.reviewed_head = self.custody = None

    def _request(self, host, method, path, headers, *, body=None, redirect=False, binary=False, limit=MAX_JSON):
        conn = self.connect(host, timeout=20)
        try:
            conn.request(method, path, body=body, headers=headers)
            with conn.getresponse() as response:
                require(response.status == (302 if redirect else 200))
                metadata = response_headers(response)
                require("link" not in metadata)
                if redirect:
                    require(len(metadata.get("location", [])) == 1)
                    return storage_destination(metadata["location"][0])
                require("location" not in metadata)
                if not binary:
                    ct = metadata.get("content-type", [])
                    require(len(ct) == 1 and ct[0].split(";", 1)[0].strip().lower()
                            in ("application/json", "application/vnd.github+json", "application/graphql-response+json"))
                return bounded_body(response, metadata, limit)
        finally:
            conn.close()

    def _get(self, key):
        # The caller cannot supply arbitrary API paths, query parameters,
        # methods, origins or versions. Derived values undergo typed
        # validation before request construction.
        paths = {"branch": "branches/main", "parent": f"actions/runs/{self.parent}/attempts/1",
                 "associated": f"commits/{self.source}/pulls?per_page=100",
                 "merge": f"commits/{self.source}",
                 "ci": f"actions/runs/{self.origin}/attempts/1",
                 "jobs": f"actions/runs/{self.origin}/attempts/1/jobs?per_page=100",
                 "artifacts": f"actions/runs/{self.origin}/artifacts?per_page=100",
                 "permission": f"collaborators/{REVIEWER}/permission"}
        if key in ("pr", "reviews", "inline", "issue", "compare"):
            number = ident(self.pr)
            reviewed_head = self.reviewed_head
            require(matches(SHA, reviewed_head))
            paths.update({"pr": f"pulls/{number}", "reviews": f"pulls/{number}/reviews?per_page=100",
                          "inline": f"pulls/{number}/comments?per_page=100", "issue": f"issues/{number}/comments?per_page=100",
                          "compare": f"compare/{self.base}...{reviewed_head}?per_page=100"})
        if key == "receipt":
            require(isinstance(self.custody, dict))
            paths["receipt"] = f"actions/artifacts/{ident(self.custody['artifact_id'])}/zip"
            size = self.custody["size"]
            require(type(size) is int and 0 < size <= MAX_ARTIFACT)
        require(key in paths)
        common = {"User-Agent": "Intelliman-reviewed-intent-rehearsal", "Accept-Encoding": "identity"}
        api_headers = {**common, "Authorization": "Bearer " + self.token,
                       "Accept": "application/vnd.github+json",
                       "X-GitHub-Api-Version": PR_API_VERSION if key == "pr" else API_VERSION}
        path = "/repos/" + REPO + "/" + paths[key]
        if key == "receipt":
            host, dest = self._request(API_HOST, "GET", path, api_headers, redirect=True)
            body = self._request(host, "GET", dest, common, binary=True, limit=size)
            require(len(body) == size)
            return body
        data = self._request(API_HOST, "GET", path, api_headers)
        return json.loads(data, object_pairs_hook=unique)

    def _threads(self):
        number = ident(self.pr)
        body = json.dumps({"query": THREAD_QUERY, "variables": {"number": number}},
                          separators=(",", ":"), ensure_ascii=True).encode("ascii")
        headers = {"User-Agent": "Intelliman-reviewed-intent-rehearsal", "Accept-Encoding": "identity",
                   "Authorization": "Bearer " + self.token, "Content-Type": "application/json",
                   "Accept": "application/json", "X-GitHub-Api-Version": API_VERSION}
        return json.loads(self._request(API_HOST, "POST", "/graphql", headers, body=body), object_pairs_hook=unique)

    def collect(self, event, shape_for_reviewed_head, raw, pin, grant):
        """Collect and check fictional facts for the exact derived candidate.

        A future native caller must obtain the actual local reviewed head
        proof and authenticated owner-grant provenance; here the supplied
        factory and grant are fixture claims. Both historical review and
        exact CI metadata predicates precede the sole derived receipt GET.
        Always return a no-authority fixture result, never raw metadata.
        """
        try:
            # Early native source and exact unique native associated PR
            # shape check before any PR-derived URL or artifact request.
            self.pr = self.reviewed_head = self.custody = None
            e = {"event": event}
            e["branch"] = self._get("branch")
            branch = e["branch"]
            require(branch.get("name") == "main" and branch.get("protected") is True
                    and branch["commit"]["sha"] == self.source)
            parent = e["parent"] = self._get("parent")
            require(exact_id(parent.get("id"), self.parent) and exact_id(parent.get("run_attempt"), 1)
                    and exact_id(parent.get("workflow_id"), WORKFLOW_ID)
                    and parent.get("head_sha") == self.source and parent.get("head_branch") == "main"
                    and parent.get("path") == WORKFLOW and parent.get("event") == "workflow_run"
                    and parent.get("status") == "in_progress" and parent.get("conclusion") is None
                    and repository(parent.get("repository")) and repository(parent.get("head_repository")))
            e["merge"] = self._get("merge")
            require(e["merge"].get("sha") == self.source and e["merge"]["commit"]["tree"]["sha"] == self.tree
                    and [p["sha"] for p in e["merge"]["parents"]] == [self.base])
            associated = e["associated"] = self._get("associated")
            require(isinstance(associated, list) and len(associated) == 1)
            p = associated[0]
            number = ident(p["number"])
            head = p["head"]["sha"]
            require(matches(SHA, head) and p.get("state") == "closed"
                    and p["base"]["ref"] == "main" and repository(p["base"]["repo"])
                    and repository(p["head"]["repo"]) and actor(p.get("user"), AUTHOR, AUTHOR_ID))
            self.pr, self.reviewed_head = number, head
            e["pr"] = self._get("pr")
            require(exact_id(e["pr"].get("number"), number)
                    and e["pr"].get("merged") is True and e["pr"].get("merge_commit_sha") == self.source
                    and e["pr"]["head"]["sha"] == head and repository(e["pr"]["head"]["repo"])
                    and e["pr"]["base"]["ref"] == "main" and repository(e["pr"]["base"]["repo"]))
            for key in ("compare", "reviews", "inline", "issue"):
                e[key] = self._get(key)
            e["threads"] = self._threads()
            for key in ("permission", "ci", "jobs", "artifacts"):
                e[key] = self._get(key)
            require(repository(e["ci"].get("repository")) and repository(e["ci"].get("head_repository")))
            require(callable(shape_for_reviewed_head) and request_blob(raw) == self.request_blob
                    and hashlib.sha256(raw).hexdigest() == self.request_sha)
            shape = shape_for_reviewed_head(head)
            require(shape["merged"] == self.source and shape["base"] == self.base
                    and shape["tree"] == self.tree and shape["reviewedHeadClaim"] == head
                    and shape["requestId"] == self.request_id and shape["requestSha256"] == self.request_sha)
            _, _, _, _, _, origin, parent, custody = check_metadata(shape, raw, pin, grant, e)
            require(origin == self.origin and parent == self.parent)
            self.custody = custody
            e["receipt"] = self._get("receipt")
            # Reopen source and original native parent after the bounded
            # artifact transfer. A later actual caller must repeat the
            # complete historical proof inside the shared serialization.
            after_branch, after_parent = self._get("branch"), self._get("parent")
            require(after_branch.get("name") == "main" and after_branch.get("protected") is True
                    and after_branch["commit"]["sha"] == self.source
                    and exact_id(after_parent.get("id"), self.parent)
                    and exact_id(after_parent.get("run_attempt"), 1)
                    and exact_id(after_parent.get("workflow_id"), WORKFLOW_ID)
                    and after_parent.get("head_sha") == self.source and after_parent.get("head_branch") == "main"
                    and after_parent.get("path") == WORKFLOW and after_parent.get("event") == "workflow_run"
                    and after_parent.get("status") == "in_progress" and after_parent.get("conclusion") is None
                    and repository(after_parent.get("repository")) and repository(after_parent.get("head_repository")))
            return rehearse(shape, raw, pin, grant, e)
        except (ValueError, TypeError, KeyError, AttributeError, RuntimeError, OSError, RecursionError, http.client.HTTPException):
            raise Stop("Stopped TEST preview entrance or metadata transport unconfirmed.") from None
