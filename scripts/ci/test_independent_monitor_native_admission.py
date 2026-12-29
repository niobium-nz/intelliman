"""Fictional registered-context guards; never contact Podman or private settings."""
import hashlib
import importlib.util
import json
import os
import sys
import subprocess
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_package_independent_monitor import RECORD

EDGE = Path(__file__).resolve().parents[1] / "direct" / "edge"
spec = importlib.util.spec_from_file_location("independent_monitor_native_admission", EDGE/"independent_monitor_native_admission.py")
native = importlib.util.module_from_spec(spec);spec.loader.exec_module(native)
spec = importlib.util.spec_from_file_location("stage_edge", EDGE/"stage_edge.py")
stage = importlib.util.module_from_spec(spec);spec.loader.exec_module(stage)
PACKAGE_SHA = "6"*64
RECORD_RAW = (json.dumps(RECORD,sort_keys=True,indent=2)+"\n").encode()
RECORD_SHA = hashlib.sha256(RECORD_RAW).hexdigest()
PACKAGE_SUMMARY = {"packageSha256": PACKAGE_SHA, "monitorRecord": RECORD, "monitorRecordSha256": RECORD_SHA}
QUERY = ("info","--format","{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}}")
CREATE_POD = ("pod","create","--name",native.POD,"--share=net","--network=pasta:-t,none,-u,none,-T,none,-U,none")
def fixture_create(role):
    return ("create","--pod",native.POD,*stage.COMMON,"--name",native.POD+"-"+role)


class NativeContextTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home=self.root/"home";self.home.mkdir(mode=0o700)
        self.runtime=self.home/".run";self.runtime.mkdir(mode=0o700)
        self.reader=self.home/native.READER_ROOT;self.reader.mkdir()
        self.graph=self.reader/"graph";self.graph.mkdir()
        self.runroot=self.runtime/"reader";self.runroot.mkdir()
        self.identity=self.home/"identity";self.identity.mkdir()
        self.intent_path=self.home/"journal"/"stage-intent.json";self.intent_path.parent.mkdir(mode=0o700)
        binary=self.reader/"bin"/"podman";binary.parent.mkdir();binary.write_bytes(b"invented wrapper");binary.chmod(0o755)
        backing=self.reader/"bin"/"real";backing.write_bytes(b"invented backing");backing.chmod(0o755)
        self.executable=binary
        self.daprd=self.home/"daprd";self.daprd.write_bytes(b"invented checked daprd");self.daprd.chmod(0o755)
        self.registration={"schema":1,"role":"monitor","environment":"TEST","queueContract":native.CONTRACT,
            "profile":"both","packageSha256":PACKAGE_SHA,"ownerUid":os.getuid() or 1000,"home":str(self.home),
            "identityRoot":str(self.identity),"engine":"isolated-reader","runtimeDir":str(self.runtime),
            "graphRoot":str(self.graph),"runRoot":str(self.runroot),
            "intentPath":str(self.intent_path),
            "engineFiles":[{"path":str(p),"sha256":native.digest(p.read_bytes()),"bytes":p.stat().st_size,
                            "uid":os.getuid() or 1000,"mode":0o755} for p in (binary,backing)],
            "privateSettingsBodyAuthorized":True,"registrationEvidenceSha256":"8"*64,
            "otherGraphAbsenceEvidenceSha256":"9"*64}
        self.guard=SimpleNamespace(summary=PACKAGE_SUMMARY,root=stage.Path(stage.__file__).resolve().parents[3],check=Mock())
        self.calls=[]
        self.pin=self.root/"monitor-release-test.json";self.pin.write_bytes(RECORD_RAW)
        pod=self.identity/native.POD;pod.mkdir(mode=0o700)
        for name in ("bus","storage"):
            directory=pod/name;directory.mkdir(mode=0o711);directory.chmod(0o711)
            (directory/"token").write_text("invented")
        self.drift=False
        self.page_backend="ScrapeCreatorsPublic"
        self.effect_failure=False
        self.runner=self.enterContext(patch.object(native,"_capture_fixed",side_effect=self.response))
        # Tests exercise private owner fixture directories under the actual
        # unprivileged test process. No real root invocation is permitted.
        if os.getuid()==0:
            self.skipTest("Requires unprivileged fictional native context.")

    def response(self, args, environment):
        self.calls.append((tuple(args),environment))
        if args[0] != str(self.executable):
            self.fail("Unexpected engine path")
        self.assertEqual(environment,{"HOME":str(self.home),"XDG_RUNTIME_DIR":str(self.runtime),
                                        "PATH":str(self.reader/"bin")+":/usr/bin:/bin"})
        self.assertEqual(args[1],"--remote=false")
        tail=tuple(args[2:])
        if tail[0]=="info" and "GraphRoot" in tail[-1]:
            text="true linux amd64 "+str(self.graph)+" "+str(self.runroot)
            if self.drift: text+=" drift"
        elif tail==QUERY: text="true linux amd64"
        elif tail[:3]==("image","inspect","--format"):
            text=("3" if tail[3]==stage.INDEPENDENT_IMAGE_LABEL else
                  "1" if "page-provider-selection" in tail[3] else RECORD["image_id"]+" linux amd64")
        elif tail[:2]==("unshare","stat"): text="1654:400\n1654:400"
        elif tail[:2] in (("secret","exists"),("volume","exists"),("image","exists")): text=""
        elif tail[:3]==("secret","inspect","--showsecret"):
            settings={"Intelliman":{"Relay":{"QueueContract":native.CONTRACT},"Watchers":{
                "FacebookPage":{"Backend":self.page_backend,"Sources":{
                    "invented_page":{"PageId":"123","WatchStartUtc":"2026-12-01T00:00:00Z"}}},
                "WhatsApp":{"Sources":{"invented_reader":{"AccountAlias":"invented","GroupId":"456@g.us"}}}}}}
            text=json.dumps([{"ID":"e"*25,"Spec":{"Name":native.POD+"-settings"},"SecretData":json.dumps(settings)}])
        elif tail[:3]==("secret","inspect","--format"): text="e"*25+" "+native.POD+"-settings"
        elif tail==CREATE_POD: text="a"*64
        elif tail[0]=="create":
            text={"dapr":"b","reader":"c","server":"d"}[tail[tail.index("--name")+1].rsplit("-",1)[1]]*64
        else: self.fail("Unexpected fictional invocation")
        if self.effect_failure and tail[0]=="create":
            raise ValueError("Exact independent monitor engine response is unconfirmed.")
        return text.encode()

    def context(self,row=None):
        raw=native.canonical(self.registration if row is None else row)
        return native.NativeContext(raw,native.digest(raw),self.guard)

    def intent(self,context, **change):
        row={"schema":1,"role":"monitor","environment":"TEST","profile":context.profile,
             "packageSha256":PACKAGE_SHA,"registrationSha256":context.registration_sha,
             "selectedGraphAbsenceEvidenceSha256":"a"*64,"oneUseAdmissionEvidenceSha256":"b"*64,
             "state":"AdmittedStoppedStage"}|change
        raw=native.canonical(row);self.intent_path.write_bytes(raw);self.intent_path.chmod(0o600)
        return native.digest(raw)

    def open_stage(self,c):
        c.hold_daprd(self.daprd,native.digest(self.daprd.read_bytes()))
        c.begin_stage(stage.__file__)
        c.invoke(("secret","inspect","--showsecret",native.POD+"-settings"))

    def begin(self,c):
        self.open_stage(c)
        c.prepare_stopped_effects(self.daprd,EDGE/"test/queues.yaml","e"*25,
                                  ("pages-key","SCRAPECREATORS_API_KEY") if c.profile in ("pages","both") else None)

    def test_reject_ambiguous_registration(self):
        for k,v in [("role","sender"),("environment","PROD"),("profile","reader-trial"),("engine","arbitrary"),
                    ("runtimeDir",str(self.home/"other")),("graphRoot",str(self.home/"other")),
                    ("privateSettingsBodyAuthorized",False),("packageSha256","0"*64),
                    ("intentPath",str(self.root/"stage-intent.json"))]:
            with self.subTest(k=k),self.assertRaises(ValueError):
                self.context(self.registration|{k:v})
        raw=native.canonical(self.registration)
        with self.assertRaises(ValueError): native.registration(raw,"0"*64,self.guard.summary)
        self.assertEqual(self.calls,[])

    def test_fixed_fences_and_no_retry(self):
        with self.context() as c:
            with self.assertRaises(ValueError): c.invoke(QUERY)
            c.bind_intent(self.intent(c))
            self.begin(c)
            self.assertEqual(c.invoke(QUERY),"true linux amd64")
            c.execute_stopped_effects()
            c.end_stage(True)
            summary=c.stage_summary()
            self.assertEqual(summary["createdCount"],3)
            self.assertFalse(summary["actualStoppedGraphVerified"])
            self.assertFalse(summary["actualDurableCompletionVerified"])
            self.assertFalse(summary["activation"])
            with self.assertRaises(ValueError): c.begin_stage(stage.__file__)
        tails=[call[0][2:] for call in self.calls]
        for i, call in enumerate(tails):
            if call==QUERY or call[0] in ("pod","create"):
                self.assertIn("GraphRoot",tails[i-1][-1]);self.assertIn("GraphRoot",tails[i+1][-1])
        self.assertGreaterEqual(self.guard.check.call_count,len(self.calls))

    def test_real_stager_source_through_bound_fictional_engine_all_profiles(self):
        for profile, expected_count, backend in (("pages",2,"ScrapeCreatorsPublic"),("pages",2,"LurkApiPublic"),
                                                  ("reader",3,"ScrapeCreatorsPublic"),("both",3,"ScrapeCreatorsPublic"),
                                                  ("both",3,"LurkApiPublic")):
            self.page_backend=backend
            with self.subTest(profile=profile,backend=backend), \
                    patch.object(stage,"MONITOR_RELEASES",{"TEST":self.pin}), \
                    patch.object(stage,"DAPR_SHA256",native.digest(self.daprd.read_bytes())), \
                    patch.object(stage.bindings,"route_settings",side_effect=AssertionError("sender reference")), \
                    patch.object(stage.bindings,"route_sender_account",side_effect=AssertionError("sender reference")):
                # Compare exact entire existing independent hosted recipe with
                # the new native recipe using the same fabricated selected data.
                ambient=[]
                def ambient_call(command,**kwargs):
                    self.assertEqual(command[:2],["podman","--remote=false"])
                    tail=tuple(command[2:])
                    ambient.append(tail)
                    environment={"HOME":str(self.home),"XDG_RUNTIME_DIR":str(self.runtime),
                                 "PATH":str(self.reader/"bin")+":/usr/bin:/bin"}
                    raw=self.response([str(self.executable),"--remote=false",*tail],environment)
                    return subprocess.CompletedProcess(command,0,stdout=raw.decode())
                with patch.dict(os.environ,{"INTELLIMAN_EDGE_IDENTITY_ROOT":str(self.identity)}), \
                        patch.object(stage.subprocess,"run",side_effect=ambient_call):
                    stage.stage("TEST",profile,RECORD["image"],self.daprd,queue_contract=native.CONTRACT,
                                expected_monitor_release_sha256=RECORD_SHA)
                expected=[cmd for cmd in ambient if cmd[0] in ("pod","create")]
                self.calls.clear()
                with patch.dict(os.environ,{"INTELLIMAN_EDGE_IDENTITY_ROOT":"/foreign","ROUTING_REFERENCES":"invalid"}), \
                        patch.object(stage.subprocess,"run",side_effect=AssertionError("ambient engine")), \
                        patch.object(stage,"checked_binary",side_effect=AssertionError("redundant Dapr pathname read")):
                    with self.context(self.registration|{"profile":profile}) as c:
                        c.bind_intent(self.intent(c))
                        result=stage.stage_registered_monitor(c,self.daprd)
                        self.assertEqual(result["createdCount"],expected_count)
                        self.assertTrue(result["sampledSelectedContextChecked"])
                        self.assertFalse(result["actualNativeAdmissionVerified"])
                        self.assertFalse(result["actualStoppedGraphVerified"])
                        self.assertFalse(result["actualDurableCompletionVerified"])
                argv=[row[0][2:] for row in self.calls]
                effects=[cmd for cmd in argv if cmd[0] in ("pod","create")]
                self.assertEqual(effects,expected)
                self.assertEqual(len(effects),expected_count+1)
                for cmd in effects:
                    self.assertNotIn("foreign"," ".join(cmd))
                    self.assertFalse(any(x.startswith(("--replace","--privileged","--publish")) for x in cmd))
                self.assertEqual(sum(cmd[:3]==("secret","inspect","--showsecret") for cmd in argv),1)
                self.assertTrue(all("invented_page" not in " ".join(cmd) and "invented_reader" not in " ".join(cmd) for cmd in argv))
                self.assertIsNone(stage._NATIVE_MONITOR_CONTEXT.get())

    def test_reuse_exact_held_daprd_path_and_refuse_alternate_or_late_drift(self):
        with self.context() as c:
            c.bind_intent(self.intent(c));self.open_stage(c)
            expected=native.digest(self.daprd.read_bytes())
            self.assertEqual(c.checked_daprd_path(self.daprd,expected),self.daprd)
            for path,digest in [(Path("/fictional/alternate"),expected),(self.daprd,"0"*64)]:
                with self.assertRaises(ValueError): c.checked_daprd_path(path,digest)
            self.daprd.write_bytes(b"fictional late change")
            with self.assertRaises(ValueError): c.checked_daprd_path(self.daprd,expected)
            self.assertFalse(c.effect_started)

    def test_typed_recipe_refuses_unbound_mounts_or_reference_before_effect(self):
        with self.context() as c:
            c.bind_intent(self.intent(c));self.open_stage(c)
            component=EDGE/"test/queues.yaml"
            credential=("pages-key","SCRAPECREATORS_API_KEY")
            for binary,yaml,ref,page in [
                (Path("/fictional/other-daprd"),component,"e"*25,credential),
                (self.daprd,Path("/fictional/foreign.yaml"),"e"*25,credential),
                (self.daprd,component,"f"*25,credential),
                (self.daprd,component,"e"*25,("foreign-key","OTHER"))]:
                with self.assertRaises(ValueError): c.prepare_stopped_effects(binary,yaml,ref,page)
            self.assertIsNone(c._effect_plan)
            self.assertFalse(c.effect_started)
            self.assertTrue(not hasattr(c,"bind_effect_plan"))
            self.assertNotIn(CREATE_POD,[i[0][2:] for i in self.calls])

    def test_refuse_partial_or_mutated_full_recipe_and_identity_drift(self):
        for alteration in ("partial","alternate-dapr","alternate-queue","alternate-identity","extra-flag"):
            with self.subTest(alteration=alteration),self.context() as c:
                c.bind_intent(self.intent(c));self.begin(c);c.invoke(CREATE_POD)
                exact=c._effect_plan[1]
                changed=list(exact)
                if alteration=="partial": changed=list(fixture_create("dapr"))
                elif alteration=="alternate-dapr": changed[changed.index("--volume")+1]="/fictional/foreign:/opt/daprd:ro"
                elif alteration=="alternate-queue": changed[changed.index("--volume",changed.index("--volume")+1)+1]="/fictional/foreign:/opt/components/queues.yaml:ro"
                elif alteration=="alternate-identity": changed[changed.index(f"{self.identity/native.POD/'bus'}:/run/intelliman-identity:ro")]="/fictional/foreign:/run/intelliman-identity:ro"
                else: changed += ["--privileged"]
                count=len(self.calls)
                with self.assertRaises(ValueError): c.invoke(changed)
                self.assertEqual(len(self.calls),count)
                self.assertTrue(c.uncertain)
        with self.context() as c:
            c.bind_intent(self.intent(c));self.begin(c);c.invoke(CREATE_POD)
            bus=self.identity/native.POD/"bus";old=bus.with_name("bus-old")
            bus.rename(old);bus.mkdir(mode=0o711);bus.chmod(0o711)
            (bus/"token").write_text("invented same")
            with self.assertRaises(ValueError): c.invoke(c._effect_plan[1])
            self.assertTrue(c.uncertain)

    def test_stable_identity_directories_bind_preflight_same_paths_and_allow_token_rotation(self):
        with self.context() as c:
            c.bind_intent(self.intent(c));self.open_stage(c)
            bus=self.identity/native.POD/"bus"
            new=bus/"next"
            new.write_text("invented replacement")
            new.replace(bus/"token")
            c.invoke(QUERY)
            bus.rename(bus.with_name("bus-old"))
            bus.mkdir(mode=0o711);bus.chmod(0o711)
            (bus/"token").write_text("invented replacement")
            with self.assertRaises(ValueError):
                c.prepare_stopped_effects(self.daprd,EDGE/"test/queues.yaml","e"*25,
                                          ("pages-key","SCRAPECREATORS_API_KEY"))
            self.assertFalse(c.effect_started)

    def test_effective_owner_must_match_before_any_engine(self):
        with patch.object(native.os,"geteuid",return_value=os.getuid()+1),self.assertRaises(ValueError):
            with self.context(): pass
        self.assertEqual(self.calls,[])

    def test_pre_effect_fence_and_private_journal_conflict(self):
        with self.context() as c:
            with self.assertRaises(ValueError): c.bind_intent(self.intent(c,state="Complete"))
        with self.context() as c:
            c.bind_intent(self.intent(c));self.begin(c)
            self.drift=True
            with self.assertRaises(ValueError): c.invoke(CREATE_POD)
            self.assertFalse(c.effect_started)
            self.assertNotIn(CREATE_POD,[i[0][2:] for i in self.calls])
        self.drift=False
        with self.context() as c:
            c.bind_intent(self.intent(c));self.begin(c)
            c.invoke(CREATE_POD)
            self.intent_path.write_bytes(self.intent_path.read_bytes()+b" ")
            with self.assertRaises(ValueError): c.invoke(c._effect_plan[1])
            self.assertTrue(c.uncertain)
            with self.assertRaises(ValueError): c.invoke(QUERY)

    def test_refuse_unreviewed_commands_and_engine_drift(self):
        with self.context() as c:
            c.bind_intent(self.intent(c));self.begin(c)
            for args in [("run","other"),("pull","foreign"),("secret","inspect","--showsecret","foreign"),
                         ("pod","start",native.POD),("pod","rm",native.POD),
                         ("image","exists","wrong"),("unshare","cat","token")]:
                with self.subTest(args=args),self.assertRaises(ValueError): c.invoke(args)
            self.executable.write_bytes(b"changed")
            with self.assertRaises(ValueError): c.invoke(CREATE_POD)
            self.assertFalse(c.effect_started)

    def test_uncertain_after_attempted_effect(self):
        with self.context() as c:
            c.bind_intent(self.intent(c));self.begin(c)
            c.invoke(CREATE_POD)
            self.effect_failure=True
            with self.assertRaises(ValueError): c.invoke(c._effect_plan[1])
            self.assertTrue(c.uncertain)
            count=len(self.calls)
            with self.assertRaises(ValueError): c.invoke(c._effect_plan[1])
            self.assertEqual(len(self.calls),count)


class BoundedCaptureTests(unittest.TestCase):
    def test_owned_local_child_finite_stdout_and_stderr(self):
        # No actual engine. Tiny synthetic local processes with invented bytes.
        environment={"PATH":os.defpath}
        self.assertEqual(native._capture_fixed([sys.executable,"-B","-c",
            "import sys;sys.stdout.buffer.write(b'x'*128);sys.stderr.buffer.write(b'y'*128)"],
            environment,limit=128,timeout=5), b"x"*128)
        for body in ("import sys;sys.stdout.buffer.write(b'private-marker'*200)",
                     "import sys;sys.stderr.buffer.write(b'private-marker'*200)",
                     "import sys;sys.stderr.write('private-marker');sys.exit(3)",
                     "import time;time.sleep(2)"):
            with self.subTest(body=body),self.assertRaisesRegex(ValueError,"^Exact independent monitor engine response is unconfirmed[.]$") as caught:
                native._capture_fixed([sys.executable,"-B","-c",body],environment,limit=128,timeout=.5)
            self.assertNotIn("private-marker",str(caught.exception))
            self.assertIsNone(caught.exception.__cause__)


class StagerPortTests(unittest.TestCase):
    def test_registered_wrong_role_or_release_refuses_before_private_observation(self):
        context=SimpleNamespace(package=SimpleNamespace(summary=PACKAGE_SUMMARY),profile="pages",invoke=Mock())
        token=stage._NATIVE_MONITOR_CONTEXT.set(context)
        try:
            for environment,profile,contract,image,expected,offline in [
                ("PROD","pages",native.CONTRACT,RECORD["image"],RECORD_SHA,False),
                ("TEST","reader",native.CONTRACT,RECORD["image"],RECORD_SHA,False),
                ("TEST","pages",None,RECORD["image"],RECORD_SHA,False),
                ("TEST","pages",native.CONTRACT,"foreign",RECORD_SHA,False),
                ("TEST","pages",native.CONTRACT,RECORD["image"],"0"*64,False),
                ("TEST","pages",native.CONTRACT,RECORD["image"],RECORD_SHA,True)]:
                with self.assertRaises(ValueError):
                    stage.stage(environment,profile,image,Path("/fictional"),queue_contract=contract,
                                expected_monitor_release_sha256=expected,offline=offline)
            context.invoke.assert_not_called()
        finally:
            stage._NATIVE_MONITOR_CONTEXT.reset(token)

    def test_exact_context_internal_seam_and_restore(self):
        context=SimpleNamespace(package=SimpleNamespace(summary=PACKAGE_SUMMARY),
                                profile="pages",identity_root=Path("/fictional/own/identity"),
                                hold_daprd=Mock(),begin_stage=Mock(),end_stage=Mock(),stage_summary=Mock(return_value={"ok":True}),
                                invoke=Mock(return_value="fictional"))
        def body(environment,profile,image,daprd,**kwargs):
            self.assertEqual((environment,profile,image,daprd),("TEST","pages",RECORD["image"],Path("/fictional/daprd")))
            self.assertEqual(kwargs,{"queue_contract":"SourcePublicationV3","expected_monitor_release_sha256":RECORD_SHA})
            self.assertEqual(stage.podman(*QUERY),"fictional")
            self.assertEqual(stage.identity_dir(native.POD,"bus"),context.identity_root/native.POD/"bus")
        with patch.object(stage,"stage",side_effect=body),patch.object(stage.subprocess,"run") as ambient:
            self.assertEqual(stage.stage_registered_monitor(context,Path("/fictional/daprd")),{"ok":True})
            ambient.assert_not_called()
        context.hold_daprd.assert_called_once_with(Path("/fictional/daprd"),stage.DAPR_SHA256)
        context.begin_stage.assert_called_once_with(stage.__file__);context.end_stage.assert_called_once_with(True)
        self.assertIsNone(stage._NATIVE_MONITOR_CONTEXT.get())
        context.end_stage.reset_mock()
        with patch.object(stage,"stage",side_effect=ValueError("invented")):
            with self.assertRaises(ValueError): stage.stage_registered_monitor(context,Path("/fictional/daprd"))
        context.end_stage.assert_called_once_with(False)
        self.assertIsNone(stage._NATIVE_MONITOR_CONTEXT.get())
