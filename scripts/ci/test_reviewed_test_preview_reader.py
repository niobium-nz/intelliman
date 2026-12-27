"""Actual disposable Git entrance + fictional injected HTTPS. No native token."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import reviewed_test_preview_reader as r
from reviewed_test_preview_metadata import REPO, REPO_ID, OPERATION
from stopped_test_preview_intent import canonical, request_id, PIN, REQUEST
from test_reviewed_test_preview_metadata import fixture, BASE, HEAD, MERGED, TREE, PARENT, CI, PR, ARTIFACT
from test_native_intent_metadata_smoke import Response

TOKEN = "fictional-token-no-live"
STORAGE = "fictionalacct.blob.core.windows.net"
LOCATION = f"https://{STORAGE}/public/receipt?sig=fictional"


def context(source):
    env = {"GITHUB_ACTIONS": "true", "RUNNER_KIND": "github-hosted",
           "GITHUB_REPOSITORY": REPO, "GITHUB_REPOSITORY_ID": str(REPO_ID),
           "GITHUB_EVENT_NAME": "workflow_run", "GITHUB_REF": "refs/heads/main",
           "GITHUB_REF_PROTECTED": "true", "GITHUB_RUN_ATTEMPT": "1",
           "GITHUB_WORKFLOW_REF": r.WORKFLOW_REF, "GITHUB_WORKFLOW_SHA": source,
           "GITHUB_SHA": source, "GITHUB_RUN_ID": str(PARENT)}
    repo = {"full_name": REPO, "id": REPO_ID}
    event = {"action": "completed", "repository": dict(repo),
             "workflow": {"id": r.VERIFY_ID, "path": r.VERIFY},
             "workflow_run": {"id": CI, "workflow_id": r.VERIFY_ID, "event": "push",
                 "head_branch": "main", "head_sha": source, "path": r.VERIFY,
                 "run_attempt": 1, "status": "completed", "conclusion": "success",
                 "repository": dict(repo), "head_repository": dict(repo)}}
    return env, event


class GitEntrance(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.git_env = {"PATH": os.defpath, "HOME": self.temp.name, "GIT_CONFIG_NOSYSTEM": "1",
                        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_GRAFT_FILE": os.devnull, "GIT_ALLOW_PROTOCOL": "",
                        "GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0",
                        "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                        "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
        self.git("init", "--quiet")
        self.git("config", "core.filemode", "true")
        self.write("src/Intelliman.Server/Program.cs", b"fictional build input\n")
        source = self.commit("fictional published source")
        self.image = "docker.io/niobiumnz/intelliman@sha256:" + "1"*64
        self.pin = canonical({"image": self.image, "image_id": "sha256:"+"2"*64,
                              "attempt": 1, "run": 50, "source": source})
        self.write(PIN, self.pin)
        self.base = self.commit("fictional checked pin")

    def git(self, *args):
        return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=self.root,
            env=self.git_env, stderr=subprocess.DEVNULL, timeout=10)

    def read(self, *args, limit):
        data = self.git(*args)
        r.require(len(data) <= limit)
        return data

    def write(self, name, raw):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)

    def commit(self, message):
        self.git("add", ".")
        self.git("-c", "commit.gpgsign=false", "commit", "--quiet", "-m", message)
        return self.git("rev-parse", "HEAD").decode().strip()

    def write_request(self):
        value = {"schema": 1, "sourceBeforeIntent": self.base, "targetEnvironment": "test",
                 "operation": OPERATION, "catalogRecordSha256": hashlib.sha256(self.pin).hexdigest(),
                 "image": self.image}
        value["requestId"] = request_id(value)
        self.write(REQUEST, canonical(value))

    def check(self, source):
        env, event = context(source)
        return r.local_entrance(env, event, self.read)

    def refused(self, source):
        with self.assertRaisesRegex(r.Stop, r"^Stopped TEST preview entrance or metadata transport unconfirmed\.$"):
            self.check(source)

    def test_unrelated_single_parent_source_is_real_local_noop(self):
        self.write("docs/unrelated.md", b"fixture\n")
        source = self.commit("unrelated documentation")
        result = self.check(source)
        self.assertEqual(result["classification"], "non-request-local-no-op")
        self.assertIs(result["tokenNeeded"], False)
        self.assertIs(result["dispatchAuthorized"], False)

    def test_exact_canonical_request_local_candidate_no_authority(self):
        self.write_request()
        source = self.commit("fictional one-file squash")
        result = self.check(source)
        self.assertEqual(result["classification"], "candidate-local-entrance-only")
        self.assertEqual(result["base"], self.base)
        self.assertTrue(result["tokenNeeded"])
        self.assertFalse(result["dispatchAuthorized"])
        self.write("docs/next.md", b"retained request not in delta\n")
        later = self.commit("unrelated source")
        self.assertEqual(self.check(later)["classification"], "non-request-local-no-op")

    def test_actual_exact_reviewed_head_tree_squash_local_shape(self):
        self.write_request()
        reviewed = self.commit("fictional reviewed head")
        self.git("reset", "--soft", self.base)
        source = self.commit("fictional squash")
        entrance = self.check(source)
        shape = r.exact_reviewed_shape(entrance, reviewed, self.read)
        self.assertEqual(shape["classification"], "local-preview-source-shape-only")
        self.assertEqual(shape["reviewedHeadClaim"], reviewed)
        self.assertFalse(shape["dispatchAuthorized"])
        self.assertFalse(shape["nativeEvidenceVerified"])
        with self.assertRaises(r.Stop):
            r.exact_reviewed_shape(entrance, self.base, self.read)
        # The original mutating-intent path is not admitted by preview.
        self.git("reset", "--hard", self.base)
        self.write("scripts/ci/stopped-test-promotion-request.json", b"fictional nonpreview")
        self.assertEqual(self.check(self.commit("different path"))["classification"], "non-request-local-no-op")

    def test_mixed_or_nonregular_request_refused(self):
        self.write_request()
        self.write("docs/extra.md", b"not one path")
        self.refused(self.commit("mixed fixture"))
        self.git("reset", "--hard", self.base)
        self.write_request()
        (self.root / REQUEST).chmod(0o755)
        self.refused(self.commit("executable request"))

    def test_source_event_and_shallow_claims_refuse(self):
        self.write_request()
        source = self.commit("fixture")
        env, event = context(source)
        for k, value in (("GITHUB_REF_PROTECTED","false"), ("GITHUB_RUN_ATTEMPT","2"),
                         ("GITHUB_EVENT_NAME","workflow_dispatch"), ("GITHUB_WORKFLOW_SHA","8"*40),
                         ("GITHUB_REPOSITORY_ID","1"), ("RUNNER_KIND","self-hosted")):
            with self.assertRaises(r.Stop):
                r.local_entrance(dict(env, **{k: value}), event, self.read)
        event["workflow_run"]["event"] = "pull_request"
        with self.assertRaises(r.Stop):
            r.local_entrance(env, event, self.read)


class Fake:
    def __init__(self, facts):
        self.facts = facts
        self.calls = []
        self.responses = []
        self.location = LOCATION
        self.bad = None
        self.second_redirect = False

    def __call__(self, host, timeout):
        assert timeout == 20
        fake = self

        class Connection:
            def request(self, method, path, body=None, headers=None):
                fake.calls.append((host,method,path,dict(headers)))
                assert headers["Accept-Encoding"] == "identity"
                if host == STORAGE:
                    assert method == "GET" and path == "/public/receipt?sig=fictional"
                    assert body is None and "Authorization" not in headers and "X-GitHub-Api-Version" not in headers
                    key = "storage"
                else:
                    assert host == r.API_HOST and headers["Authorization"] == "Bearer " + TOKEN
                    paths = {
                        "branch": "branches/main", "parent": f"actions/runs/{PARENT}/attempts/1",
                        "associated": f"commits/{MERGED}/pulls?per_page=100", "merge": f"commits/{MERGED}",
                        "pr": f"pulls/{PR}", "compare": f"compare/{BASE}...{HEAD}?per_page=100",
                        "reviews": f"pulls/{PR}/reviews?per_page=100", "inline": f"pulls/{PR}/comments?per_page=100",
                        "issue": f"issues/{PR}/comments?per_page=100", "permission": "collaborators/5he11/permission",
                        "ci": f"actions/runs/{CI}/attempts/1", "jobs": f"actions/runs/{CI}/attempts/1/jobs?per_page=100",
                        "artifacts": f"actions/runs/{CI}/artifacts?per_page=100", "receipt": f"actions/artifacts/{ARTIFACT}/zip"}
                    if method == "POST":
                        assert path == "/graphql" and json.loads(body) == {"query": r.THREAD_QUERY, "variables": {"number": PR}}
                        key = "threads"
                    else:
                        assert method == "GET" and body is None
                        key, = [k for k,v in paths.items() if path == "/repos/"+REPO+"/"+v]
                    assert headers["X-GitHub-Api-Version"] == (r.PR_API_VERSION if key=="pr" else r.API_VERSION)
                self.key = key

            def getresponse(self):
                key = self.key
                if fake.bad == (key, "redirect"):
                    response = Response(302, [("Location", LOCATION)], raw=b"ignored")
                elif fake.bad == (key, "paginate"):
                    response = Response(200, [("Content-Type","application/json"), ("Link", "next")], value=fake.facts[key])
                elif fake.bad == (key, "403"):
                    response = Response(403, value={"error":"fictional"})
                elif key == "receipt":
                    response = Response(302, [("Location", fake.location)], raw=b"ignored")
                elif key == "storage":
                    response = (Response(302,[("Location", LOCATION)],raw=b"ignored") if fake.second_redirect else
                        Response(200,[("Content-Length",str(len(fake.facts["receipt"])))],raw=fake.facts["receipt"]))
                else:
                    response = Response(value=fake.facts[key])
                fake.responses.append((key,response))
                return response

            def close(self):
                pass
        return Connection()


class Transport(unittest.TestCase):
    def setUp(self):
        self.shape, self.raw, self.pin, self.grant, self.facts = fixture()
        self.entrance = {"schema": 1, "classification": "candidate-local-entrance-only",
            "source": MERGED, "base": BASE, "tree": TREE, "parentRun": PARENT, "originCI": CI,
            "requestSha256": self.shape["requestSha256"], "requestId": self.shape["requestId"],
            "requestBlob": r.request_blob(self.raw), "tokenNeeded": True,
            "nativeEvidenceVerified": False, "dispatchAuthorized": False}
        self.fake = Fake(self.facts)

    def collect(self):
        reader = r.InjectedReadOnly(self.entrance, TOKEN, self.fake)
        def local(head):
            self.assertEqual(head, HEAD)
            return self.shape
        return reader.collect(self.facts["event"], local, self.raw, self.pin, self.grant)

    def refused(self):
        with self.assertRaisesRegex(r.Stop,r"^Stopped TEST preview entrance or metadata transport unconfirmed\.$"):
            self.collect()

    def test_fictional_fixed_https_metadata_policy_and_single_artifact(self):
        got = self.collect()
        self.assertTrue(got["fixtureShapeVerified"])
        self.assertFalse(got["dispatchAuthorized"])
        self.assertFalse(got["nativeTransportVerified"])
        self.assertEqual(sum(host==STORAGE for host,*_ in self.fake.calls),1)
        self.assertEqual(sum(key=="receipt" for key,_ in self.fake.responses),1)
        self.assertTrue(all(resp.closed for _,resp in self.fake.responses))
        receipt = [resp for key,resp in self.fake.responses if key=="receipt"][0]
        self.assertEqual(receipt.reads,[])

    def test_unknown_association_or_review_custody_refuses_before_receipt(self):
        for k in ("associated", "permission", "reviews", "threads", "current-parent"):
            self.setUp()
            if k == "associated": self.facts["associated"].append(copy.deepcopy(self.facts["associated"][0]))
            elif k == "permission": self.facts["permission"]["permission"] = "read"
            elif k == "reviews": self.facts["reviews"][0]["state"] = "DISMISSED"
            elif k == "threads": self.facts["threads"]["errors"] = False
            elif k == "current-parent": self.facts["parent"]["event"] = "workflow_dispatch"
            self.refused()
            self.assertFalse(any(key=="receipt" for key,_ in self.fake.responses))

    def test_metadata_redirect_pagination_or_403_refuses_no_other_origin(self):
        for key, failure in (("pr","redirect"),("associated","paginate"),("permission","403"),("reviews","paginate")):
            self.setUp()
            self.fake.bad = (key, failure)
            self.refused()
            self.assertFalse(any(host!=r.API_HOST for host,*_ in self.fake.calls))

    def test_artifact_one_known_token_free_storage_hop_only(self):
        for location, second in (("https://evil.example/other?sig=x",False),(LOCATION,True),
                                 ("http://"+STORAGE+"/x?sig=y",False)):
            self.setUp()
            self.fake.location,self.fake.second_redirect=location,second
            self.refused()
            storage_calls=[x for x in self.fake.calls if x[0]!=r.API_HOST]
            self.assertEqual(len(storage_calls),int(second))
            self.assertTrue(all("Authorization" not in x[-1] for x in storage_calls))

    def test_preview_and_mutating_intent_domain_are_distinct(self):
        from stopped_test_promotion_intent import request_id as install_id, OPERATION as install_operation
        from stopped_test_preview_intent import parse_request, request_id
        raw = self.raw
        value = json.loads(raw)
        self.assertNotEqual(request_id(value), install_id(value))
        value["operation"] = install_operation
        value["requestId"] = request_id(value)
        with self.assertRaises(ValueError):
            parse_request(canonical(value))

    def test_local_shape_changed_never_fetches_receipt(self):
        self.shape["requestSha256"]="8"*64
        self.refused()
        self.assertFalse(any(key=="receipt" for key,_ in self.fake.responses))


if __name__ == "__main__":
    unittest.main()
