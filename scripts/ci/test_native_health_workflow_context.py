"""Scheduled and explicit native health admission remains exact TEST-only."""
import unittest

from azure_native_edge_health import checked_context, verify_controller
from package_native_health import FILES, MANIFEST, checked_files, digest
from test_package_native_health import SOURCE, package


class NativeHealthWorkflowContextTests(unittest.TestCase):
    def test_scheduled_and_manual_are_same_fixed_scope(self):
        for event in ("schedule", "workflow_dispatch"):
            env = {"GITHUB_REPOSITORY": "niobium-nz/intelliman", "GITHUB_REF": "refs/heads/main",
                   "GITHUB_REF_PROTECTED": "true", "GITHUB_EVENT_NAME": event,
                   "GITHUB_RUN_ATTEMPT": "1", "STAGE": "PROD"}
            self.assertEqual(checked_context(env), "TEST")

    def test_wrong_or_replayed_context_refused(self):
        env = {"GITHUB_REPOSITORY": "niobium-nz/intelliman", "GITHUB_REF": "refs/heads/main",
               "GITHUB_REF_PROTECTED": "true", "GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ATTEMPT": "1"}
        for key, value in (("GITHUB_REPOSITORY", "fork/intelliman"), ("GITHUB_REF", "refs/heads/feature/test"),
                           ("GITHUB_REF_PROTECTED", "false"), ("GITHUB_EVENT_NAME", "pull_request"),
                           ("GITHUB_RUN_ATTEMPT", "2")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                checked_context(dict(env, **{key: value}))


class NativeControllerProvenanceTests(unittest.TestCase):
    def test_real_manifest_reconstruction_on_main_ancestor_source(self):
        body=package()
        blobs=checked_files(body,SOURCE,digest(body))
        request="b"*40
        controller={"source":SOURCE,"manifestSha256":digest(blobs[MANIFEST]),"filesVerified":len(FILES)+1}
        reply={"schema":2,"source":request,"controller":controller}
        calls=[]
        def read(source,name):
            self.assertEqual(SOURCE,source);calls.append(name);return blobs[name]
        self.assertEqual({**controller,"sourceVerified":True},verify_controller(reply,request,
                         lambda source,head:source==SOURCE and head==request,read))
        self.assertEqual(list(FILES),calls)
        calls.clear()
        self.assertEqual({"sourceVerified":False,"reason":"legacy-receipt"},
                         verify_controller({"schema":1,"source":request},request,lambda *_:False,read))
        self.assertEqual([],calls)
        for wrong in ({**reply,"source":SOURCE},{**reply,"schema":1},
                      {**reply,"controller":{**controller,"manifestSha256":"c"*64}},
                      {**reply,"controller":{**controller,"filesVerified":1}}):
            with self.assertRaises(ValueError):verify_controller(wrong,request,lambda *_:True,read)
        with self.assertRaises(ValueError):verify_controller(reply,request,lambda *_:False,read)
        with self.assertRaises(ValueError):verify_controller(reply,request,lambda *_:True,
            lambda source,name:b"altered" if name==FILES[0] else blobs[name])
