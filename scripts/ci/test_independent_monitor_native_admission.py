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


class DedicatedRoleIdentityTests(unittest.TestCase):
    def test_actual_fixed_owner_and_public_candidate_pins_are_not_generic(self):
        self.assertEqual((native.DEDICATED_OWNER,native.DEDICATED_UID,native.DEDICATED_HOME),("x5he11",1000,"/home/x5he11"))
        self.assertEqual(native.DEDICATED_ROOT,"intelliman-monitor-test-engine-6.2.1-8757ea4fc631")
        self.assertEqual(native.DEDICATED_ENGINE_PINS,{"podman":(70537944,"8757ea4fc6318ec6c36b73ea57b42b1a184ffd14e23d996439ac2e7e7858c8df"),
            "pasta":(1462768,"01a45b68d27a607f024c96c52abb87af8eb5ae5fbe6b15e33e4a66de68cc675b"),
            "netavark":(15562944,"9ffa03d7af29e20593bc03e49a638f8a7dc97d79da6f65b65b35f9ea496c6dc5"),
            "aardvark-dns":(3395080,"86248f007300a4b7466c726eddbee8e82328ef33922ce560eb34cb880c21bb90")})
        self.assertEqual(native.DEDICATED_SYSTEM_TOOLS["/usr/bin/stat"],0o755)
        self.assertEqual(native.DEDICATED_STAT,"/usr/bin/stat")
        self.assertEqual(native.DEDICATED_DEFAULT_SYSCTLS,("net.ipv4.ping_group_range=0 0",))
        self.assertEqual(native.DEDICATED_VENDOR_VERSION_PINS,{
            "netavark":native.digest(b"netavark 2.1.0"),"aardvark-dns":native.digest(b"aardvark-dns 2.1.0"),
            "pasta":"7c8800d993b6e029d169a878d4f72801c67034cb0d69f644bf509d58367f9877"})
        self.assertEqual(native.DEDICATED_HOST_OVERRIDE_FILES,("/etc/containers/containers.conf","/etc/containers/storage.conf"))
        self.assertEqual(native.DEDICATED_HOST_STORAGE_POLICY,"/usr/share/containers/storage.conf")
        self.assertEqual(set(native.DEDICATED_HOST_OVERRIDE_DIRECTORIES),{
            "/etc/containers/containers.conf.d","/etc/containers/containers.rootless.conf.d",
            "/etc/containers/storage.conf.d","/etc/containers/storage.rootless.conf.d",
            "/usr/share/containers/containers.conf.d","/usr/share/containers/containers.rootless.conf.d",
            "/usr/share/containers/storage.conf.d","/usr/share/containers/storage.rootless.conf.d"})
        self.assertEqual(native.DEDICATED_SYSTEM_TOOLS["/usr/bin/newuidmap"],0o4755)
        self.assertEqual(native.DEDICATED_SYSTEM_TOOLS["/usr/bin/newgidmap"],0o4755)
        self.assertEqual(native.DEDICATED_PUBLIC_UID,0)
        self.assertEqual(native.DEDICATED_MAPPING_LINKS,{"newuidmap":"/usr/bin/newuidmap","newgidmap":"/usr/bin/newgidmap"})


class DedicatedNativeContextTests(unittest.TestCase):
    """Entirely invented isolated owner/public dependency files and mocked engine.

    The fixed actual owner constants are only substituted here for a disposable
    local private directory. No system helper/process or real user data touched.
    """
    def setUp(self):
        if os.getuid()==0:self.skipTest("Requires unprivileged fictional native context.")
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve();self.uid=os.getuid()
        self.home=self.root/"home";self.home.mkdir(mode=0o700)
        self.public=self.root/"public";self.public.mkdir(mode=0o700)
        pb=self.public/"bin";pb.mkdir(mode=0o700);pol=self.public/"policy";pol.mkdir(mode=0o700)
        self.enterContext(patch.object(native,"DEDICATED_HOME",str(self.home)))
        self.enterContext(patch.object(native,"DEDICATED_UID",self.uid));self.enterContext(patch.object(native,"DEDICATED_PUBLIC_UID",self.uid))
        self.enterContext(patch.object(native.pwd,"getpwuid",return_value=SimpleNamespace(pw_name=native.DEDICATED_OWNER,pw_dir=str(self.home))))
        self.paths=native.dedicated_paths();paths=self.paths
        for path in (paths["root"],paths["bin"],paths["mapping"],paths["configuration"],paths["xdgConfig"],paths["root"]/"data",paths["xdgData"],paths["processHome"],paths["processHomeConfig"],paths["processHomeContainers"],paths["runtime"],paths["graph"],paths["runroot"],paths["temporary"],paths["identity"],paths["intent"].parent):path.mkdir(mode=0o700)
        pins={}
        for name in ("podman","pasta","netavark","aardvark-dns"):
            p=paths["bin"]/name;p.write_bytes(("invented nonengine "+name).encode());p.chmod(0o700)
            pins[name]=(p.stat().st_size,native.digest(p.read_bytes()))
        self.enterContext(patch.object(native,"DEDICATED_ENGINE_PINS",pins))
        self.system={str(pb/n):m for n,m in (("conmon",0o755),("crun",0o755),("stat",0o755),("newuidmap",0o4755),("newgidmap",0o4755))}
        self.helper_versions={"netavark":"netavark 2.1.0","aardvark-dns":"aardvark-dns 2.1.0",
                              "pasta":"pasta invented build\nInvented public version text\n",
                              "conmon":"conmon version 2.1.10, commit: invented",
                              "crun":"crun version 1.14.1\ncommit: invented"}
        self.version_hashes={n:native.digest(v.encode("ascii")) for n,v in self.helper_versions.items()}
        self.enterContext(patch.object(native,"DEDICATED_VENDOR_VERSION_PINS",{n:self.version_hashes[n] for n in ("netavark","aardvark-dns","pasta")}))
        for path,mode in self.system.items():
            p=Path(path);p.write_bytes(("invented nonexecutable public support "+p.name).encode());p.chmod(mode)
        fuse=pb/"fuse-overlayfs";fuse.write_bytes(b"invented fuse helper, never invoked");fuse.chmod(0o755)
        self.enterContext(patch.object(native,"DEDICATED_SYSTEM_TOOLS",self.system));self.enterContext(patch.object(native,"DEDICATED_FUSE_TOOL",str(fuse)))
        self.enterContext(patch.object(native,"DEDICATED_CONMON",str(pb/"conmon")));self.enterContext(patch.object(native,"DEDICATED_OCI_RUNTIME",str(pb/"crun")))
        self.stat_path=pb/"stat";self.enterContext(patch.object(native,"DEDICATED_STAT",str(self.stat_path)))
        links={n:str(pb/n) for n in ("newuidmap","newgidmap")};self.enterContext(patch.object(native,"DEDICATED_MAPPING_LINKS",links))
        for n,target in links.items():(paths["mapping"]/n).symlink_to(target)
        policies=[pol/n for n in ("containers.conf","seccomp.json","policy.json")]
        for path in policies:path.write_bytes(b"invented public policy, no real configuration");path.chmod(0o644)
        self.enterContext(patch.object(native,"DEDICATED_HOST_POLICY_PATHS",tuple(map(str,policies))))
        self.enterContext(patch.object(native,"DEDICATED_SECCOMP",str(pol/"seccomp.json")))
        self.host_mounts=tuple(str(pol/n) for n in ("mounts-etc.conf","mounts-usr.conf"));self.enterContext(patch.object(native,"DEDICATED_HOST_MOUNT_PATHS",self.host_mounts))
        self.host_overrides=tuple(str(pol/n) for n in ("containers-etc.conf","storage-etc.conf"))
        self.storage_policy=str(pol/"storage-usr.conf")
        self.host_override_dirs=tuple(str(pol/("override-"+str(i))) for i in range(8))
        for key,value in (("DEDICATED_HOST_OVERRIDE_FILES",self.host_overrides),("DEDICATED_HOST_STORAGE_POLICY",self.storage_policy),
                          ("DEDICATED_HOST_OVERRIDE_DIRECTORIES",self.host_override_dirs)):
            self.enterContext(patch.object(native,key,value))
        self.fake_proc=self.public/"proc";self.fake_proc.mkdir(mode=0o700);(self.fake_proc/"sys").mkdir(mode=0o700)
        self.enterContext(patch.object(native,"FIPS_ROOT",self.fake_proc));self.enterContext(patch.object(native,"_procfs_magic",return_value=native.PROCFS_MAGIC))
        self.enterContext(patch.object(native,"_dedicated_public_parents",return_value=[self.root,self.public,pb,pol]))
        self.executable=paths["bin"]/"podman";self.graph=paths["graph"];self.runroot=paths["runroot"];self.identity=paths["identity"];self.intent_path=paths["intent"]
        self.daprd=self.home/"daprd";self.daprd.write_bytes(b"invented checked daprd");self.daprd.chmod(0o755)
        self.pin=self.root/"monitor-release-test.json";self.pin.write_bytes(RECORD_RAW)
        pod=self.identity/native.POD;pod.mkdir(mode=0o700)
        for name in ("bus","storage"):
            d=pod/name;d.mkdir(mode=0o711);d.chmod(0o711);(d/"token").write_text("invented")
        self.guard=SimpleNamespace(summary=PACKAGE_SUMMARY,root=stage.Path(stage.__file__).resolve().parents[3],check=Mock())
        self.row={"schema":2,"role":"monitor","environment":"TEST","queueContract":native.CONTRACT,"profile":"both","engine":"dedicated-monitor",
            "ownerUid":self.uid,"home":str(self.home),"identityRoot":str(self.identity),"runtimeDir":str(paths["runtime"]),"graphRoot":str(self.graph),"runRoot":str(self.runroot),"intentPath":str(self.intent_path),"packageSha256":PACKAGE_SHA,
            "registrationEvidenceSha256":"8"*64,"otherGraphAbsenceEvidenceSha256":"9"*64,"configurationEvidenceSha256":"a"*64,"publicDependencyEvidenceSha256":"b"*64,"storageEvidenceSha256":"c"*64,"userBusEvidenceSha256":None,
            "privateSettingsBodyAuthorized":True,"storageMode":"native-overlay","cgroupManager":"cgroupfs","apparmorProfile":"fictional-profile",
            "hostMountsEvidenceSha256":"d"*64,"hostMountEntries":[{"path":path,"state":"Absent"} for path in self.host_mounts],
            "fipsEvidenceSha256":"e"*64,"fipsObservation":"Absent",
            "hostOverrideFiles":[{"path":path,"state":"Absent"} for path in self.host_overrides],
            "hostStoragePolicy":{"path":self.storage_policy,"state":"Absent"},
            "hostOverrideDirectories":[{"path":path,"state":"Absent"} for path in self.host_override_dirs],
            "helperVersionSha256":dict(self.version_hashes),
            "engineFiles":[self.file_record(paths["bin"]/n) for n in pins],"systemFiles":[self.file_record(Path(n)) for n in self.system],"hostPolicyFiles":[self.file_record(p) for p in policies]}
        self.write_configs();self.calls=[];self.changed_path=None;self.changed_version=None
        self.runner=self.enterContext(patch.object(native,"_capture_fixed",side_effect=self.response))

    def file_record(self,p):
        return {"path":str(p),"sha256":native.digest(p.read_bytes()),"bytes":p.stat().st_size,"uid":self.uid,"mode":p.stat().st_mode&0o7777}

    def configs(self):
        p=self.paths;row=self.row;q=json.dumps;env=native._dedicated_environment(p,row)
        cc='\n'.join(('[engine]',
            f'helper_binaries_dir = [{q(str(p["bin"]))}]',f'conmon_path = [{q(native.DEDICATED_CONMON)}]',
            'runtime = "crun"','runtime_path = []','env = []',f'conmon_env_vars = [{q("PATH="+env["PATH"])}]',
            'remote = false','hooks_dir = []','cdi_spec_dirs = []',
            f'static_dir = {q(str(p["graph"]/"libpod"))}',f'tmp_dir = {q(str(p["runtime"]/"libpod-tmp"))}',f'volume_path = {q(str(p["graph"]/"volumes"))}',f'image_copy_tmp_dir = {q(str(p["temporary"]))}',f'cgroup_manager = {q(row["cgroupManager"])}',
            '[engine.runtimes]',f'crun = [{q(native.DEDICATED_OCI_RUNTIME)}]',
            '[network]','network_backend = "netavark"',f'network_config_dir = {q(str(p["graph"]/"networks"))}',
            'default_rootless_network_cmd = "pasta"','rootless_port_forwarder = "rootlessport"','netavark_plugin_dirs = []','pasta_options = []','firewall_driver = ""',
            '[containers]',f'apparmor_profile = {q(row["apparmorProfile"])}',f'seccomp_profile = {q(native.DEDICATED_SECCOMP)}','env_host = false','env = []','http_proxy = false','devices = []','volumes = []','mounts = []','annotations = []','init = false',
            'privileged = false','default_sysctls = ["net.ipv4.ping_group_range=0 0"]','cgroupns = "private"','cgroups = "enabled"','ipcns = "shareable"',
            'pidns = "private"','utsns = "private"','netns = "private"','userns = ""',
            '[secrets]','driver = "file"','[secrets.opts]',f'root = {q(str(p["graph"]/"secrets"))}',''))
        mount=native.DEDICATED_FUSE_TOOL if row['storageMode']=='fuse-overlay' else ''
        sc='\n'.join(('[storage]','driver = "overlay"',f'graphroot = {q(str(p["graph"]))}',f'runroot = {q(str(p["runroot"]))}',f'rootless_storage_path = {q(str(p["graph"]))}', 'transient_store = false','[storage.options]','additionalimagestores = []','[storage.options.overlay]',f'mount_program = {q(mount)}','mountopt = "nodev"',''))
        return cc.encode(),sc.encode()

    def write_configs(self,transform=lambda a,b:(a,b)):
        cc,sc=transform(*self.configs())
        names=("containers.conf","storage.conf")
        for name,body in zip(names,(cc,sc)):
            p=self.paths["configuration"]/name;p.write_bytes(body);p.chmod(0o600)
        self.row['configurationFiles']=[self.file_record(self.paths['configuration']/n) for n in names]

    def context(self,row=None):
        raw=native.canonical(self.row if row is None else row);return native.NativeContext(raw,native.digest(raw),self.guard)
    intent=NativeContextTests.intent
    open_stage=NativeContextTests.open_stage
    begin=NativeContextTests.begin

    def response(self,args,environment):
        self.calls.append((tuple(args),dict(environment)))
        self.assertEqual(args[:2],[str(self.executable),"--remote=false"])
        self.assertEqual(environment,native._dedicated_environment(self.paths,self.row))
        self.assertNotIn(":/usr/bin",environment['PATH']);self.assertNotIn('CONTAINERS_HELPER_BINARY_DIR',environment)
        self.assertEqual(environment['HOME'],str(self.paths['processHome']));self.assertNotEqual(environment['HOME'],str(self.home))
        tail=tuple(args[2:]);p=self.paths
        if tail[0]=="info" and "GraphRoot" in tail[-1]:
            text=" ".join(("true","linux","amd64",str(self.graph),str(self.runroot),"overlay",str(self.graph/"volumes"),"false",self.row["cgroupManager"],"v2","netavark","pasta","rootlessport",str(p["bin"]/"netavark"),str(p["bin"]/"aardvark-dns"),str(p["bin"]/"pasta"),native.DEDICATED_CONMON,"crun",native.DEDICATED_OCI_RUNTIME,"true","true",native.DEDICATED_SECCOMP,"false","6.2.1"))
            if self.changed_path:text=text.replace(str(p["bin"]/"aardvark-dns"),self.changed_path)
            for name,field in native.DEDICATED_VERSION_FIELDS:
                self.assertIn('{{printf "%q" '+field+'}}',tail[-1])
                value=self.helper_versions[name]
                if self.changed_version and name==self.changed_version[0]:value=self.changed_version[1]
                text+="\n"+json.dumps(value,ensure_ascii=True)
        elif tail==QUERY:text="true linux amd64"
        elif tail[:3]==("image","inspect","--format"):
            text=("3" if tail[3]==stage.INDEPENDENT_IMAGE_LABEL else "1" if "page-provider-selection" in tail[3] else RECORD["image_id"]+" linux amd64")
        elif tail[:2]==("unshare",str(self.stat_path)):
            self.assertEqual(tail,("unshare",str(self.stat_path),"-c","%u:%a",str(self.identity/native.POD/"storage/token"),str(self.identity/native.POD/"bus/token")))
            text="1654:400\n1654:400"
        elif tail[:2] in (("secret","exists"),("volume","exists"),("image","exists")):text=""
        elif tail[:3]==("secret","inspect","--showsecret"):
            settings={"Intelliman":{"Relay":{"QueueContract":native.CONTRACT},"Watchers":{"FacebookPage":{"Backend":"ScrapeCreatorsPublic","Sources":{"invented_page":{"PageId":"123","WatchStartUtc":"2026-12-01T00:00:00Z"}}},"WhatsApp":{"Sources":{"invented_reader":{"AccountAlias":"invented","GroupId":"456@g.us"}}}}}}
            text=json.dumps([{"ID":"e"*25,"Spec":{"Name":native.POD+"-settings"},"SecretData":json.dumps(settings)}])
        elif tail[:3]==("secret","inspect","--format"):text="e"*25+" "+native.POD+"-settings"
        elif tail==CREATE_POD:text="a"*64
        elif tail[0]=="create":text={"dapr":"b","reader":"c","server":"d"}[tail[tail.index("--name")+1].rsplit("-",1)[1]]*64
        else:self.fail("Unexpected fictional invocation")
        return text.encode()

    def test_dedicated_registration_rejects_wrong_owner_paths_role_helpers_and_evidence(self):
        self.assertEqual(self.context().reg['schema'],2)
        for field,value in (("home",str(self.root/"foreign")),("ownerUid",self.uid+1),("role","sender"),("environment","PROD"),("engine","system"),("graphRoot",str(self.home/"system-graph")),("runtimeDir",str(self.home/"shared-runtime")),("publicDependencyEvidenceSha256","bad"),("configurationEvidenceSha256",None),("apparmorProfile","unconfined"),("engineFiles",self.row['engineFiles'][:-1]),("systemFiles",self.row['systemFiles'][:-1]),("cgroupManager","automatic"),("storageMode","vfs"),("userBusEvidenceSha256","1"*64)):
            with self.subTest(field=field),self.assertRaises(ValueError):self.context(self.row|{field:value})
        extra=dict(self.row['engineFiles'][0],sha256='1'*64)
        with self.assertRaises(ValueError):self.context(self.row|{'engineFiles':[extra,*self.row['engineFiles'][1:]]})
        self.assertEqual(self.calls,[])

    def test_entry_has_no_engine_query_before_exact_intent_and_no_direct_command(self):
        with self.context() as c:
            self.assertEqual(self.calls,[])
            with self.assertRaises(ValueError):c._run_fixed(("run","foreign"))
            with self.assertRaises(ValueError):c.fence()
            c.bind_intent(self.intent(c));self.assertEqual(len(self.calls),1)
            with self.assertRaises(ValueError):c._run_fixed(("run","foreign"))
            self.assertEqual(len(self.calls),1)
        self.assertEqual(len(self.calls),1)

    def test_restricted_path_no_ambient_alternate_and_mapping_references_exact(self):
        import shutil
        p=self.paths
        env=native._dedicated_environment(p,self.row)
        self.assertEqual(shutil.which('pasta',path=env['PATH']),str(p['bin']/"pasta"));self.assertEqual(shutil.which('netavark',path=env['PATH']),str(p['bin']/"netavark"))
        self.assertIsNone(shutil.which('conmon',path=env['PATH']));self.assertIsNone(shutil.which('crun',path=env['PATH']))
        self.assertIsNone(shutil.which('stat',path=env['PATH'])) # only the held explicit dedicated path is ever used
        self.assertEqual(os.readlink(p['mapping']/"newuidmap"),native.DEDICATED_MAPPING_LINKS['newuidmap'])
        (p['bin']/"pasta").unlink();self.assertIsNone(shutil.which('pasta',path=env['PATH']))
        with self.assertRaises(ValueError),self.context():pass
        self.assertEqual(self.calls,[])

    def test_dedicated_helper_capability_present_or_unconfirmed_refuses_before_engine(self):
        import errno
        target=(self.paths['bin']/"pasta").stat();real=os.getxattr
        def selected(fd,key):
            if isinstance(fd,int) and os.fstat(fd).st_ino==target.st_ino:return b'invented capability metadata'
            return real(fd,key)
        with patch.object(native.os,'getxattr',side_effect=selected),self.assertRaises(ValueError),self.context():pass
        self.assertEqual(self.calls,[])
        with patch.object(native.os,'getxattr',side_effect=OSError(errno.EOPNOTSUPP,'invented unconfirmed metadata')),self.assertRaises(ValueError),self.context():pass
        self.assertEqual(self.calls,[])

    def test_wrong_or_extra_mapping_link_and_helper_names_refused_before_engine(self):
        p=self.paths;foreign=p['bin']/"foreign";foreign.write_bytes(b"fictional");foreign.chmod(0o700)
        with self.assertRaises(ValueError),self.context():pass
        foreign.unlink();link=p['mapping']/"newuidmap";link.unlink();link.symlink_to(native.DEDICATED_MAPPING_LINKS['newgidmap'])
        with self.assertRaises(ValueError),self.context():pass
        self.assertEqual(self.calls,[])

    def test_passive_config_rejects_unsafe_selector_drift_even_if_new_hash_supplied(self):
        mutations=[lambda cc,sc:(cc.replace(b'network_backend = "netavark"',b'network_backend = "cni"'),sc),
            lambda cc,sc:(cc.replace(b'env = []',b'env = ["PATH=/usr/bin"]',1),sc),
            lambda cc,sc:(cc.replace(b'hooks_dir = []',b'hooks_dir = ["/tmp/foreign"]'),sc),
            lambda cc,sc:(cc.replace(b'firewall_driver = ""',b'firewall_driver = "none"'),sc),
            lambda cc,sc:(cc.replace(b'remote = false',b'remote = true'),sc),
            lambda cc,sc:(cc,sc.replace(b'additionalimagestores = []',b'additionalimagestores = ["/foreign"]')),
            lambda cc,sc:(cc,sc.replace(b'mountopt = "nodev"',b'mountopt = "dev"')),
            lambda cc,sc:(cc,sc.replace(b'mount_program = ""',b'mount_program = "/foreign"'))]
        for transform in mutations:
            self.write_configs(transform)
            with self.assertRaises(ValueError),self.context():pass
        self.write_configs();self.assertEqual(self.calls,[])

    def test_exact_passive_config_and_role_path_attachment_fence(self):
        with self.context() as c:
            c.bind_intent(self.intent(c));count=len(self.calls)
            path=self.paths['configuration']/"containers.conf"
            with path.open('r+b') as f:
                first=f.read(1);f.seek(0);f.write(first);f.flush();os.fsync(f.fileno())
            with self.assertRaises(ValueError):c.fence()
            self.assertEqual(len(self.calls),count)

    def test_environment_or_registration_drift_refused_before_next_engine(self):
        with self.context() as c:
            c.bind_intent(self.intent(c));count=len(self.calls)
            c.environment['PATH']='/usr/bin:/bin'
            with self.assertRaises(ValueError):c.fence()
            self.assertTrue(c.uncertain);c.environment=dict(c._dedicated.environment)
            with self.assertRaises(ValueError):c.fence()
            self.assertEqual(len(self.calls),count)
        with self.context() as c:
            c.bind_intent(self.intent(c));count=len(self.calls);c.reg['publicDependencyEvidenceSha256']='1'*64
            with self.assertRaises(ValueError):c.fence()
            self.assertEqual(len(self.calls),count)

    def test_actual_engine_info_path_result_must_match_registered_role(self):
        self.changed_path='/usr/lib/podman/aardvark-dns'
        with self.context() as c:
            with self.assertRaises(ValueError):c.bind_intent(self.intent(c))
            self.assertFalse(c.effect_started)
        self.assertEqual(len(self.calls),1)

    def test_full_existing_stopped_recipe_through_dedicated_mocked_context(self):
        with patch.object(stage,"MONITOR_RELEASES",{"TEST":self.pin}),patch.object(stage,"DAPR_SHA256",native.digest(self.daprd.read_bytes())),patch.object(stage.subprocess,"run",side_effect=AssertionError("ambient engine")):
            with self.context() as c:
                self.assertEqual(self.calls,[]);c.bind_intent(self.intent(c));v=stage.stage_registered_monitor(c,self.daprd)
                self.assertEqual(v['createdCount'],3);self.assertFalse(v['actualNativeAdmissionVerified']);self.assertFalse(v['actualStoppedGraphVerified']);self.assertFalse(v['activation'])
        tails=[call[0][2:] for call in self.calls];self.assertEqual(sum(t[0] in ('pod','create') for t in tails),4)
        unshare=[t for t in tails if t[0]=="unshare"]
        self.assertEqual(unshare,[("unshare",str(self.stat_path),"-c","%u:%a",
                                  str(self.identity/native.POD/"storage/token"),str(self.identity/native.POD/"bus/token"))])
        for i,t in enumerate(tails):
            if t==QUERY or t[0] in ('pod','create'):
                self.assertIn('GraphRoot',tails[i-1][-1]);self.assertIn('GraphRoot',tails[i+1][-1])
        self.assertTrue(all(not any(x.startswith(('--replace','--privileged','--publish')) for x in t) for t in tails))

    def test_storage_mode_or_bus_scope_explicit_not_implicit_fallback(self):
        row=dict(self.row,storageMode='fuse-overlay')
        with self.assertRaises(ValueError):self.context(row)
        row=dict(self.row,cgroupManager='systemd')
        with self.assertRaises(ValueError):self.context(row)
        row['userBusEvidenceSha256']='a'*64
        self.assertEqual(native._dedicated_environment(self.paths,row)['DBUS_SESSION_BUS_ADDRESS'],f'unix:path=/run/user/{self.uid}/bus')
        self.assertNotIn('DBUS_SESSION_BUS_ADDRESS',native._dedicated_environment(self.paths,self.row));self.assertEqual(self.calls,[])

    def test_failed_first_dedicated_engine_query_is_uncertain_and_never_repeated(self):
        self.changed_path='/usr/lib/podman/aardvark-dns'
        with self.context() as c:
            with self.assertRaises(ValueError):c.bind_intent(self.intent(c))
            self.assertTrue(c.uncertain);self.assertFalse(c.effect_started);count=len(self.calls)
            self.changed_path=None
            with self.assertRaises(ValueError):c.fence()
            with self.assertRaises(ValueError):c.hold_daprd(self.daprd,native.digest(self.daprd.read_bytes()))
            self.assertEqual(len(self.calls),count)

    def test_config_attributed_array_append_not_allowed(self):
        # Upstream configfile.Slice can append rather than replace when an
        # inline append attribute is supplied; not permitted in selected role lists.
        def append(cc,sc):return cc.replace(b'helper_binaries_dir = [',b'helper_binaries_dir = [{append=true}, '),sc
        self.write_configs(append)
        with self.assertRaises(ValueError),self.context():pass
        self.assertEqual(self.calls,[])

    def test_separate_process_home_ignores_shared_user_mount_path_without_reading(self):
        # The hypothetical preexisting account mounts file represents unrelated
        # shared work. This source does not read or touch it, and never uses
        # actual login HOME for the dedicated engine's upstream lookup.
        shared=self.home/".config/containers/mounts.conf";shared.parent.mkdir(parents=True);shared.write_text('/invented/shared:/invented/guest\n')
        self.assertNotEqual(native._dedicated_environment(self.paths,self.row)['HOME'],str(self.home))
        with self.context() as c:
            c.bind_intent(self.intent(c))
            self.assertTrue(self.calls)
        self.assertEqual(shared.read_text(),'/invented/shared:/invented/guest\n')
        role_override=self.paths['processHomeContainers']/"mounts.conf";role_override.write_text('/invented/foreign:/guest\n')
        count=len(self.calls)
        with self.assertRaises(ValueError),self.context():pass
        self.assertEqual(len(self.calls),count)

    def test_shared_public_mount_presence_or_active_entries_refuse_not_hidden_override(self):
        chosen=Path(self.host_mounts[0]);chosen.write_text('# invented no subscriptions\n');chosen.chmod(0o644)
        # Earlier absence no longer qualifies even though newly present bytes
        # look harmless. Do not silently expand custody/choose an override.
        with self.assertRaises(ValueError),self.context():pass
        self.row['hostMountEntries'][0]=self.file_record(chosen)|{'state':'PresentEmptySubscriptions'}
        with self.context() as c:
            c.bind_intent(self.intent(c));count=len(self.calls)
        chosen.write_text('/invented/public-mounted-host:/guest\n');chosen.chmod(0o644)
        self.row['hostMountEntries'][0]=self.file_record(chosen)|{'state':'PresentEmptySubscriptions'}
        with self.assertRaises(ValueError),self.context():pass
        self.assertEqual(len(self.calls),count)
    def test_explicit_empty_present_public_mount_file_preserved(self):
        chosen=Path(self.host_mounts[1]);chosen.write_bytes(b'');chosen.chmod(0o644)
        self.row['hostMountEntries'][1]=self.file_record(chosen)|{'state':'PresentEmptySubscriptions'}
        with self.context() as c:c.bind_intent(self.intent(c))
        self.assertEqual(len(self.calls),1)
    def test_fixed_fips_absence_or_disabled_only_and_no_policy_mutation(self):
        crypto=self.fake_proc/'sys/crypto';crypto.mkdir(mode=0o700);flag=crypto/'fips_enabled';flag.write_text('0\n');flag.chmod(0o444)
        with self.assertRaises(ValueError),self.context():pass # prior absence not silently reclassified
        self.row['fipsObservation']='Disabled'
        with self.context() as c:
            c.bind_intent(self.intent(c));count=len(self.calls)
            flag.chmod(0o644);flag.write_text('1\n');flag.chmod(0o444)
            with self.assertRaises(ValueError):c.fence()
            self.assertEqual(len(self.calls),count)
        flag.chmod(0o644);flag.write_text('1\n');flag.chmod(0o444)
        with self.assertRaises(ValueError),self.context():pass
        self.assertEqual(len(self.calls),count)
        self.assertEqual(flag.read_text(),'1\n')
    def test_selected_absolute_stat_missing_or_drift_refuses_prior_to_engine(self):
        raw=self.stat_path.read_bytes();self.stat_path.unlink()
        with self.assertRaises(ValueError),self.context():pass
        self.assertEqual(self.calls,[])
        self.stat_path.write_bytes(raw);self.stat_path.chmod(0o755)
        self.row["systemFiles"]=[self.file_record(Path(n)) for n in self.system]
        with self.context() as c:
            c.bind_intent(self.intent(c));count=len(self.calls)
            self.stat_path.write_bytes(b"invented changed stat")
            with self.assertRaises(ValueError):c.fence()
            self.assertEqual(len(self.calls),count);self.assertTrue(c.uncertain)

    def test_helper_versions_are_positive_bound_and_no_failure_retry(self):
        for name,changed in (("netavark",""),("aardvark-dns","aardvark-dns 0.1.0"),
                             ("pasta","pasta invented build"),("conmon","Unknown"),("crun","crun version 9.1.2")):
            self.changed_version=(name,changed);count=len(self.calls)
            with self.subTest(name=name),self.context() as c:
                with self.assertRaises(ValueError):c.bind_intent(self.intent(c))
                self.assertTrue(c.uncertain);self.assertFalse(c.effect_started)
                with self.assertRaises(ValueError):c.fence()
            self.assertEqual(len(self.calls),count+1)
            self.intent_path.unlink()
        self.changed_version=None
        self.row["helperVersionSha256"]["netavark"]="0"*64
        with self.assertRaises(ValueError):self.context()
        self.row["helperVersionSha256"]=dict(self.version_hashes)
        # Even a deliberately supplied exact hash of an invalid system
        # version shape is not positive native helper qualification.
        self.row["helperVersionSha256"]["conmon"]=native.digest(b"Unknown")
        self.changed_version=("conmon","Unknown")
        with self.context() as c:
            with self.assertRaises(ValueError):c.bind_intent(self.intent(c))

    def test_dedicated_default_privilege_namespaces_and_infra_pulls_refused(self):
        mutations=[lambda cc,sc:(cc.replace(b'privileged = false',b'privileged = true'),sc),
            lambda cc,sc:(cc.replace(b'privileged = false',b'privileged = false\nPrivileged = true'),sc),
            lambda cc,sc:(cc.replace(b'[containers]',b'[Containers]'),sc),
            lambda cc,sc:(cc.replace(b'pidns = "private"',b'pidns = "host"'),sc),
            lambda cc,sc:(cc.replace(b'ipcns = "shareable"',b'ipcns = "host"'),sc),
            lambda cc,sc:(cc.replace(b'userns = ""',b'userns = "host"'),sc),
            lambda cc,sc:(cc.replace(b'cgroupns = "private"',b'cgroupns = "host"'),sc),
            lambda cc,sc:(cc.replace(b'utsns = "private"',b'utsns = "host"'),sc),
            lambda cc,sc:(cc.replace(b'netns = "private"',b'netns = "host"'),sc),
            lambda cc,sc:(cc.replace(b'cgroups = "enabled"',b'cgroups = "disabled"'),sc),
            lambda cc,sc:(cc.replace(b'[containers]',b'[containers]\nbase_hosts_file = "/invented"'),sc),
            lambda cc,sc:(cc.replace(b'[containers]',b'[containers]\ndefault_capabilities = ["CAP_SYS_ADMIN"]'),sc),
            lambda cc,sc:(cc.replace(b'default_sysctls = ["net.ipv4.ping_group_range=0 0"]',b'default_sysctls = ["invented=1"]'),sc),
            lambda cc,sc:(cc.replace(b'[engine]',b'[engine]\ninfra_image = "invented/image:tag"'),sc),
            lambda cc,sc:(cc.replace(b'[engine]',b'[engine]\ninfra_command = "/invented"'),sc)]
        for transform in mutations:
            self.write_configs(transform)
            with self.assertRaises(ValueError),self.context():pass
        self.write_configs(lambda cc,sc:(cc.replace(b'[containers]',b'[containers]\ndefault_capabilities = ["CAP_CHOWN"]'),sc))
        with self.context():pass
        self.assertEqual(self.calls,[])

    def test_exact_active_public_distro_default_sysctl_required_not_broadened(self):
        explicit=b'default_sysctls = ["net.ipv4.ping_group_range=0 0"]'
        for replacement in (b'', b'default_sysctls = []',
            b'default_sysctls = ["net.ipv4.ping_group_range=0 2147483647"]',
            b'default_sysctls = ["net.ipv4.ping_group_range=0 0", "invented=1"]',
            b'default_sysctls = ["net.ipv4.ping_group_range=0 0", "net.ipv4.ping_group_range=0 0"]',
            b'default_sysctls = [{append=true}, "net.ipv4.ping_group_range=0 0"]',
            b'Default_Sysctls = ["net.ipv4.ping_group_range=0 0"]'):
            self.write_configs(lambda cc,sc:(cc.replace(explicit,replacement),sc))
            with self.assertRaises(ValueError),self.context():pass
        self.write_configs()
        with self.context():pass
        self.assertEqual(self.calls,[])

    def test_native_role_log_defaults_cannot_create_external_log_or_disable_eventer(self):
        for table,setting in ((b'[engine]',b'events_logfile_path = "/invented/external.log"'),
                              (b'[engine]',b'events_logger = "none"'),
                              (b'[engine]',b'events_logger = "journald"'),
                              (b'[containers]',b'log_path = "/invented/external.log"'),
                              (b'[containers]',b'log_driver = "none"')):
            self.write_configs(lambda cc,sc:(cc.replace(table,table+b'\n'+setting),sc))
            with self.assertRaises(ValueError),self.context():pass
        self.write_configs(lambda cc,sc:(cc.replace(b'[engine]',b'[engine]\nevents_logger = "file"\nevents_logfile_path = ""')
            .replace(b'[containers]',b'[containers]\nlog_driver = "k8s-file"\nlog_path = ""'),sc))
        with self.context():pass
        self.assertEqual(self.calls,[])

    def test_competing_storage_options_and_case_aliases_refused(self):
        for setting in (b'additionallayerstores = ["/invented"]',b'mountopt = "dev"',b'ignore_chown_errors = "true"',
                        b'skip_mount_home = "true"',b'force_mask = 511',b'MountOpt = "dev"'):
            self.write_configs(lambda cc,sc:(cc,sc.replace(b'[storage.options]',b'[storage.options]\n'+setting)))
            with self.assertRaises(ValueError),self.context():pass
        self.write_configs(lambda cc,sc:(cc,sc.replace(b'[storage.options.overlay]',b'[storage.options.overlay]\nforce_mask = "0777"')))
        with self.assertRaises(ValueError),self.context():pass
        self.assertEqual(self.calls,[])

    def test_fixed_public_override_files_and_storage_baseline_custody(self):
        chosen=Path(self.host_overrides[0]);chosen.write_text('# invented comment only\n');chosen.chmod(0o644)
        with self.assertRaises(ValueError),self.context():pass
        self.row["hostOverrideFiles"][0]=self.file_record(chosen)|{"state":"PresentEmptyOverrides"}
        baseline=Path(self.storage_policy);baseline.write_text('# invented externally reviewed storage baseline\n');baseline.chmod(0o644)
        self.row["hostStoragePolicy"]=self.file_record(baseline)|{"state":"PresentReviewed"}
        with self.context() as c:
            c.bind_intent(self.intent(c));count=len(self.calls)
            baseline.write_text('# invented changed baseline\n')
            with self.assertRaises(ValueError):c.fence()
            self.assertTrue(c.uncertain);self.assertEqual(len(self.calls),count)
        self.row["hostStoragePolicy"]=self.file_record(baseline)|{"state":"PresentReviewed"}
        chosen.write_text('[containers]\nprivileged = true\n');chosen.chmod(0o644)
        self.row["hostOverrideFiles"][0]=self.file_record(chosen)|{"state":"PresentEmptyOverrides"}
        with self.assertRaises(ValueError),self.context():pass
        self.assertEqual(len(self.calls),count)

    def test_unknown_or_nonempty_public_dropins_refuse_without_member_read(self):
        path=Path(self.host_override_dirs[0]);path.mkdir(mode=0o700)
        with self.assertRaises(ValueError),self.context():pass
        self.row["hostOverrideDirectories"][0]["state"]="Empty"
        with self.context() as c:
            c.bind_intent(self.intent(c));count=len(self.calls)
            entry=path/"invented-opaque";entry.write_text("invented")
            with self.assertRaises(ValueError):c.fence()
            self.assertTrue(c.uncertain);self.assertEqual(len(self.calls),count)
        with self.assertRaises(ValueError),self.context():pass
        entry.unlink();path.rmdir()
        with self.assertRaises(ValueError),self.context():pass
        self.assertEqual(len(self.calls),count)

    def test_close_failure_after_only_dedicated_query_is_sticky_uncertain(self):
        c=self.context();c.__enter__();c.bind_intent(self.intent(c));count=len(self.calls)
        self.assertFalse(c.effect_started)
        first=c.files[0];original=first.close
        def fail_after_close():original();raise OSError("invented closure uncertainty")
        with patch.object(first,"close",side_effect=fail_after_close),self.assertRaises(ValueError):
            c.__exit__(None,None,None)
        self.assertTrue(c.uncertain);self.assertTrue(all(file.fd is None for file in c.files))
        self.assertEqual(c._dedicated.held,[]);self.assertEqual(len(self.calls),count)
        with self.assertRaises(ValueError):c.fence()

    def test_unknown_public_fips_filesystem_refuses_without_read_or_engine(self):
        with patch.object(native,'_procfs_magic',return_value=0),self.assertRaises(ValueError),self.context():pass
        self.assertEqual(self.calls,[])


class BoundedCaptureClosurePrecisionTests(unittest.TestCase):
    def test_selector_close_failure_attempts_owned_child_and_both_pipes(self):
        child=Mock();child.stdout=Mock();child.stderr=Mock();child.stdout.fileno.return_value=11;child.stderr.fileno.return_value=12
        child.poll.return_value=None;child.wait.return_value=0;child.stdout.close.side_effect=OSError('invented close failure')
        selector=Mock();selector.get_map.return_value={1:True};selector.select.return_value=[];selector.close.side_effect=OSError('invented selector close failure')
        with patch.object(native.subprocess,'Popen',return_value=child),patch.object(native.selectors,'DefaultSelector',return_value=selector),patch.object(native.os,'set_blocking'):
            with self.assertRaisesRegex(ValueError,'^Exact independent monitor engine response is unconfirmed[.]$'):
                native._capture_fixed(['fictional'],{},limit=32,timeout=1)
        selector.close.assert_called_once_with();child.kill.assert_called_once_with();child.wait.assert_called_once_with(timeout=5)
        child.stdout.close.assert_called_once_with();child.stderr.close.assert_called_once_with()

    def test_late_natural_exit_unqualified_no_unneeded_child_stop(self):
        child=Mock();child.stdout=Mock();child.stderr=Mock();child.stdout.fileno.return_value=11;child.stderr.fileno.return_value=12
        selector=Mock();selector.get_map.return_value={};now=[0.0]
        def wait(*,timeout):now[0]=2;return 0
        child.wait.side_effect=wait;child.poll.return_value=0
        with patch.object(native.subprocess,'Popen',return_value=child),patch.object(native.selectors,'DefaultSelector',return_value=selector),patch.object(native.os,'set_blocking'),patch.object(native.time,'monotonic',side_effect=lambda:now[0]):
            with self.assertRaisesRegex(ValueError,'^Exact independent monitor engine response is unconfirmed[.]$'):
                native._capture_fixed(['fictional'],{},limit=32,timeout=1)
        child.kill.assert_not_called();selector.close.assert_called_once_with();child.stdout.close.assert_called_once_with();child.stderr.close.assert_called_once_with()
