from copy import deepcopy
import json
import unittest

from edge_handoff_store import CONTAINER, Store, checksum, compact, create, key, receipt, verify
from prepared_routing import reopen
from test_prepared_routing import Fixture

IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "a"*64


class Memory(Store):
    def __init__(self, stage, initial=None, loss=False, write_after_loss=True):
        super().__init__(stage, "fictional")
        self.data = initial
        self.loss = loss
        self.write_after_loss = write_after_loss
        self.puts = 0
        self.gets = 0

    def get(self, revision, image):
        key(self.stage, revision, image)
        self.gets += 1
        return self.data

    def create_once(self, revision, image, body):
        self.puts += 1
        if self.data is not None:
            raise ValueError("conditional creation must not replace")
        if self.write_after_loss:
            self.data = body
        if self.loss:
            raise OSError("simulated lost response")


class BlobHandoffTests(unittest.TestCase):
    def init(self, stage="TEST"):
        f = Fixture(stage)
        verified = reopen(f.read, stage, f.rev)
        return f, create(verified, IMAGE)

    def test_private_bundle_and_redacted_receipt(self):
        f, body = self.init()
        values = verify(body, stage=f.stage, revision=f.rev, image=IMAGE, expected_digest=checksum(body))
        self.assertEqual(2, len(values))
        self.assertNotIn(b"100@g.us", body)
        self.assertIn(b"200@g.us", body)
        output = receipt(body, stage=f.stage, revision=f.rev, image=IMAGE, stored=False)
        self.assertFalse(output["privateHandoffVerified"])
        self.assertFalse(output["activated"])
        for secret in ("north", "200@g.us", "100@g.us", values[0]["id"], values[1]["id"]):
            self.assertNotIn(secret, json.dumps(output))
        self.assertEqual("/"+CONTAINER+"/"+f.rev+"/"+IMAGE.rsplit(":",1)[1]+".json",key(f.stage,f.rev,IMAGE))

    def test_no_replace_or_repeat_and_independent_readback(self):
        f, body = self.init()
        store = Memory(f.stage)
        self.assertTrue(store.stage_bundle(f.rev, IMAGE, body))
        self.assertEqual(1, store.puts)
        self.assertEqual(2, store.gets)
        self.assertFalse(store.stage_bundle(f.rev, IMAGE, body))
        self.assertEqual(1, store.puts)
        changed = Memory(f.stage, initial=b"different")
        with self.assertRaises(ValueError):
            changed.stage_bundle(f.rev, IMAGE, body)
        self.assertEqual(0, changed.puts)

    def test_lost_response_reconciled_exactly_once_or_refuses(self):
        f, body = self.init()
        lost = Memory(f.stage, loss=True)
        self.assertTrue(lost.stage_bundle(f.rev, IMAGE, body))
        self.assertEqual(1, lost.puts)
        self.assertEqual(2, lost.gets)
        absent = Memory(f.stage, loss=True, write_after_loss=False)
        with self.assertRaises(ValueError):
            absent.stage_bundle(f.rev, IMAGE, body)
        self.assertEqual(1, absent.puts)
        self.assertEqual(2, absent.gets)

    def test_wrong_stage_digest_or_extra_profile_rejected(self):
        f, body = self.init()
        with self.assertRaises(ValueError):
            verify(body, stage="PROD", revision=f.rev, image=IMAGE, expected_digest=checksum(body))
        with self.assertRaises(ValueError):
            verify(body, stage=f.stage, revision=f.rev, image=IMAGE, expected_digest="f"*64)
        obj=json.loads(body); obj["profiles"].append(deepcopy(obj["profiles"][0]))
        bad=compact(obj)
        with self.assertRaises(ValueError):
            verify(bad, stage=f.stage, revision=f.rev, image=IMAGE, expected_digest=checksum(bad))

    def test_native_conditional_put_only_exact_path_and_headers(self):
        calls=[]
        class Response:
            status=201
            def __enter__(self): return self
            def __exit__(self, *args): return False
        class Connection:
            def request(self,*args,**kwargs): calls.append((args,kwargs))
            def getresponse(self):return Response()
            def close(self):pass
        def connector(host,timeout):
            self.assertEqual("intellimanstdtest.blob.core.windows.net",host)
            return Connection()
        f, body = self.init()
        store=Store(f.stage,"fictional",connect=connector)
        store.create_once(f.rev,IMAGE,body)
        self.assertEqual(1,len(calls))
        args, kwargs = calls[0]
        self.assertEqual(("PUT",key(f.stage,f.rev,IMAGE)),args)
        self.assertEqual("*",kwargs["headers"]["If-None-Match"])
        self.assertEqual("BlockBlob",kwargs["headers"]["x-ms-blob-type"])
        self.assertEqual(body,kwargs["body"])


if __name__ == "__main__":
    unittest.main()
