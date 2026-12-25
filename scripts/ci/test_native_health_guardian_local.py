from datetime import datetime,timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from native_health_guardian_local import LocalJournal, LocalPort, local_transition
from native_health_transition_guard import guard,make_plan
from package_native_health import checked_files,digest,MANIFEST,UNITS,stage
from test_package_native_health import package, SOURCE

NOW=datetime(2026,12,25,tzinfo=timezone.utc)
HEALTH={"environment":"TEST","engineVerified":True,"graphFreeBytes":13_000_000_000,
        "memoryFreeBytes":1_000_000_000,"observedOwnPods":2,"observedRunningPods":0,"unconfirmedOwnPods":0,
        "additionalPodCount":0,"readOnly":True,"allOwnedPodsStopped":True,"providerContact":False,"mutations":0}


def setup(directory):
    root=Path(directory)/"health";root.mkdir(mode=0o700)
    units=Path(directory)/"units";units.mkdir(mode=0o700)
    archives={SOURCE:package(),"b"*40:package(source="b"*40,changes={"scripts/direct/edge/health_issuer.py":b"fictional new code"})}
    versions=[]
    for source,body in archives.items():
        sha=digest(body);files=checked_files(body,source,sha)
        stage(root,body,source,sha,minimum_free=0)
        versions.append({"source":source,"packageSha256":sha,"manifestSha256":digest(files[MANIFEST])})
        if source==SOURCE:
            for name in UNITS:
                path=units/Path(name).name;path.write_bytes(files[name]);path.chmod(0o600)
    (root/"current").symlink_to(root/SOURCE,target_is_directory=True)
    plan=make_plan("123",versions[0],versions[1],NOW)
    return root,units,archives,plan


class LocalGuardianTests(unittest.TestCase):
    def test_real_owner_mode_journal_inspect_is_read_only_and_foreign_symlink_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            root,units,archives,plan=setup(temp);j=LocalJournal(root,plan["requestId"])
            self.assertIsNone(j.get("intent"));self.assertFalse(j.parent.exists())
            j.create("intent",plan)
            self.assertEqual(plan,j.get("intent"));self.assertEqual(0o600,j.path("intent").stat().st_mode&0o777)
            with self.assertRaises(FileExistsError):j.create("intent",{"foreign":True})
            self.assertEqual(plan,j.get("intent"))
            with self.assertRaises(ValueError):j.get("../foreign")
            elsewhere=Path(temp)/"preserve";elsewhere.write_bytes(b"unrelated")
            j.path("candidate-proof").symlink_to(elsewhere)
            with self.assertRaises((ValueError,OSError)):j.get("candidate-proof")
            self.assertEqual(b"unrelated",elsewhere.read_bytes())

    def test_real_checked_link_change_and_immutable_journal_with_exact_fictional_process_proof(self):
        with tempfile.TemporaryDirectory() as temp:
            root,units,archives,plan=setup(temp)
            j=LocalJournal(root,plan["requestId"]);seen=[]
            def run(args,**options):
                seen.append((args,options))
                target=next(v for v in (plan["prior"],plan["candidate"]) if str(root/v["source"]/"scripts/direct/edge/health_issuer.py")==args[3])
                self.assertEqual(root/target["source"],(root/"current").resolve())
                self.assertEqual(["/usr/bin/python3","-I","-B"],args[:3])
                self.assertEqual(["TEST","--verify-controller",plan["requestId"]],args[4:])
                self.assertEqual(subprocess.DEVNULL,options["stdin"])
                self.assertEqual(45,options["timeout"])
                result={"schema":1,"requestId":plan["requestId"],"source":target["source"],
                        "manifestSha256":target["manifestSha256"],"health":HEALTH,"readOnly":True,"providerContact":False,"mutations":0}
                return subprocess.CompletedProcess(args,0,stdout=json.dumps(result).encode())
            p=LocalPort(root,units,plan,archives,lambda _:HEALTH,lambda:True,lambda:True,run=run,minimum_free=0)
            self.assertEqual("not-started",guard(j,p,plan,lambda:NOW)["status"])
            self.assertFalse(j.directory.exists())
            result=guard(j,p,plan,lambda:NOW,apply=True)
            self.assertEqual("candidate-verified",result["status"])
            self.assertEqual(1,len(seen));self.assertEqual(root/plan["candidate"]["source"],(root/"current").resolve())
            self.assertEqual(j.get("switch"),local_transition(root,plan))
            self.assertEqual(result,guard(j,p,plan,lambda:NOW,apply=True));self.assertEqual(1,len(seen))
            self.assertEqual(1,len(list((root/"transitions").iterdir())))

    def test_real_exact_reverse_transition_preserves_both_packages_and_unit_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root,units,archives,plan=setup(temp);j=LocalJournal(root,plan["requestId"])
            before={p.name:p.read_bytes() for p in units.iterdir()}
            def run(args,**options):
                if str(root/plan["candidate"]["source"]) in args[3]:return subprocess.CompletedProcess(args,2,stdout=b"")
                v=plan["prior"]
                result={"schema":1,"requestId":plan["requestId"],"source":v["source"],"manifestSha256":v["manifestSha256"],
                        "health":HEALTH,"readOnly":True,"providerContact":False,"mutations":0}
                return subprocess.CompletedProcess(args,0,stdout=json.dumps(result).encode())
            p=LocalPort(root,units,plan,archives,lambda _:HEALTH,lambda:True,lambda:True,run=run,minimum_free=0)
            result=guard(j,p,plan,lambda:NOW,apply=True)
            self.assertEqual("restored-verified",result["status"]);self.assertEqual(root/SOURCE,(root/"current").resolve())
            self.assertEqual(j.get("rollback"),local_transition(root,plan,j.get("switch")["transitionId"]))
            self.assertEqual(2,len(list((root/"transitions").iterdir())))
            self.assertEqual(before,{p.name:p.read_bytes() for p in units.iterdir()})
            self.assertTrue((root/plan["candidate"]["source"]).is_dir())
            self.assertTrue((root/plan["prior"]["source"]).is_dir())

    def test_explicit_rollback_reverses_only_previous_verified_successful_switch(self):
        with tempfile.TemporaryDirectory() as temp:
            root,units,archives,plan=setup(temp);j=LocalJournal(root,plan["requestId"])
            def process_for(request,fail=False):
                def run(args,**options):
                    if fail:return subprocess.CompletedProcess(args,1,stdout=b"")
                    v=request["candidate"]
                    payload={"schema":1,"requestId":request["requestId"],"source":v["source"],"manifestSha256":v["manifestSha256"],
                             "health":HEALTH,"readOnly":True,"providerContact":False,"mutations":0}
                    return subprocess.CompletedProcess(args,0,stdout=json.dumps(payload).encode())
                return run
            port=LocalPort(root,units,plan,archives,lambda _:HEALTH,lambda:True,lambda:True,run=process_for(plan),minimum_free=0)
            self.assertEqual("candidate-verified",guard(j,port,plan,lambda:NOW,apply=True)["status"])
            original=make_plan("124",plan["candidate"],plan["prior"],NOW,rollback_of=plan["requestId"])
            restore=LocalJournal(root,original["requestId"])
            port=LocalPort(root,units,original,archives,lambda _:HEALTH,lambda:True,lambda:True,run=process_for(original),minimum_free=0)
            self.assertEqual("explicit-rollback-verified",guard(restore,port,original,lambda:NOW,apply=True)["status"])
            self.assertEqual(j.get("switch")["transitionId"],restore.get("switch")["rollbackOf"])
            self.assertEqual(root/SOURCE,(root/"current").resolve())
            self.assertEqual(2,len(list((root/"transitions").iterdir())))

    def test_explicit_rollback_target_failure_is_held_not_reversed_a_second_time(self):
        with tempfile.TemporaryDirectory() as temp:
            root,units,archives,plan=setup(temp);j=LocalJournal(root,plan["requestId"])
            def passed(args,**opts):
                v=plan["candidate"]
                payload={"schema":1,"requestId":plan["requestId"],"source":v["source"],"manifestSha256":v["manifestSha256"],
                         "health":HEALTH,"readOnly":True,"providerContact":False,"mutations":0}
                return subprocess.CompletedProcess(args,0,stdout=json.dumps(payload).encode())
            p=LocalPort(root,units,plan,archives,lambda _:HEALTH,lambda:True,lambda:True,run=passed,minimum_free=0)
            guard(j,p,plan,lambda:NOW,apply=True)
            restore=make_plan("124",plan["candidate"],plan["prior"],NOW,rollback_of=plan["requestId"])
            rj=LocalJournal(root,restore["requestId"])
            p=LocalPort(root,units,restore,archives,lambda _:HEALTH,lambda:True,lambda:True,
                        run=lambda *a,**kw:subprocess.CompletedProcess([],2,stdout=b""),minimum_free=0)
            result=guard(rj,p,restore,lambda:NOW,apply=True)
            self.assertEqual("candidate-failed-held",result["status"])
            self.assertEqual(result,guard(rj,p,restore,lambda:NOW,apply=True))
            self.assertIsNone(rj.get("rollback-intent"))
            self.assertEqual(2,len(list((root/"transitions").iterdir())))

    def test_missing_or_malformed_process_result_never_rolls_back(self):
        with tempfile.TemporaryDirectory() as temp:
            root,units,archives,plan=setup(temp);j=LocalJournal(root,plan["requestId"])
            p=LocalPort(root,units,plan,archives,lambda _:HEALTH,lambda:True,lambda:True,
                        run=lambda args,**opts:subprocess.CompletedProcess(args,0,stdout=b'{"unexpected":true}'),minimum_free=0)
            result=guard(j,p,plan,lambda:NOW,apply=True)
            self.assertEqual("candidate-unconfirmed",result["status"]);self.assertIsNone(j.get("rollback-intent"))
            p.run=lambda *args,**opts:(_ for _ in ()).throw(subprocess.TimeoutExpired(args,45))
            self.assertEqual("candidate-unconfirmed",guard(j,p,plan,lambda:NOW,apply=True)["status"])
            self.assertEqual(1,len(list((root/"transitions").iterdir())))

    def test_changed_base_unit_or_guardian_lock_refuses_before_any_link_change(self):
        with tempfile.TemporaryDirectory() as temp:
            root,units,archives,plan=setup(temp);j=LocalJournal(root,plan["requestId"])
            with patch("native_health_guardian_local.subprocess.run",side_effect=AssertionError("must not launch")):
                p=LocalPort(root,units,plan,archives,lambda _:HEALTH,lambda:True,lambda:False,minimum_free=0)
                with self.assertRaises(ValueError):guard(j,p,plan,lambda:NOW,apply=True)
                p.lock=lambda:True
                next(units.iterdir()).write_bytes(b"foreign unit")
                with self.assertRaises(ValueError):guard(j,p,plan,lambda:NOW,apply=True)
            self.assertEqual(root/SOURCE,(root/"current").resolve())
            self.assertFalse(j.directory.exists())

if __name__=="__main__":unittest.main()
