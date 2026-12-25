from datetime import datetime,timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from package_native_health import canonical,checked_files,digest,MANIFEST,UNITS,stage
from native_health_guardian_enrollment import checked_enrollment,dropin,systemd_scope,exclusive,SERVICE,TIMER,DROPIN,ENROLLMENT
from test_package_native_health import package,SOURCE
from test_native_health_guardian_local import setup,HEALTH
from native_health_guardian_local import LocalJournal,LocalPort
from native_health_transition_guard import guard
from test_native_health_guardian_mailbox import Store
from edge_handoff import compact

EDGE=Path(__file__).resolve().parents[1]/"direct/edge"
sys.path.insert(0,str(EDGE))
from native_health_guardian_host import host_tick

NOW=datetime(2026,12,25,tzinfo=timezone.utc)

def write_mode(path,data):
    path.write_bytes(data);path.chmod(0o600)


def enroll(root,units,body):
    guardian=root/"guardian";guardian.mkdir(mode=0o700)
    sha=digest(body);stage(guardian,body,SOURCE,sha,minimum_free=0)
    write_mode(guardian/(SOURCE+".tar.gz"),body)
    files=checked_files(body,SOURCE,sha)
    v={"source":SOURCE,"packageSha256":sha,"manifestSha256":digest(files[MANIFEST])}
    (units/(SERVICE+".d")).mkdir(mode=0o700)
    write_mode(units/DROPIN,dropin(SOURCE))
    expected={"schema":1,"environment":"TEST","initialVersion":v,"guardianVersion":v,
              "baseUnits":{Path(name).name:digest(files[name]) for name in UNITS},"dropinSha256":digest(dropin(SOURCE))}
    write_mode(root/ENROLLMENT,canonical(expected))
    return expected,guardian/SOURCE


class GuardianEnrollmentTests(unittest.TestCase):
    def test_exact_stable_enrollment_and_independent_base_and_dropin(self):
        with tempfile.TemporaryDirectory() as temp:
            root,units,archives,plan=setup(temp)
            expected,running=enroll(root,units,archives[SOURCE])
            self.assertEqual((expected,archives[SOURCE]),checked_enrollment(root,units,running))
            with self.assertRaises(ValueError):checked_enrollment(root,units,root/SOURCE)
            write_mode(units/(SERVICE+".d")/"foreign.conf",b"foreign")
            with self.assertRaises(ValueError):checked_enrollment(root,units,running)
            (units/(SERVICE+".d")/"foreign.conf").unlink()
            write_mode(units/DROPIN,b"foreign")
            with self.assertRaises(ValueError):checked_enrollment(root,units,running)

    def test_actual_exclusive_owner_lock_and_no_reuse_after_exit(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            with exclusive(root) as held:
                self.assertTrue(held())
                with self.assertRaises(OSError):
                    with exclusive(root):pass
            self.assertFalse(held())
            with exclusive(root) as held2:self.assertTrue(held2())

    def test_only_exact_systemd_owned_pre_start_context(self):
        units=Path("/fictional/.config/systemd/user");inv="a"*32
        fields={"FragmentPath":str(units/SERVICE),"DropInPaths":str(units/DROPIN),"LoadState":"loaded",
                "ActiveState":"activating","SubState":"start-pre","InvocationID":inv}
        def run(args,**kwargs):
            self.assertEqual(["/usr/bin/systemctl","--user","show",SERVICE,"--no-pager"],args[:5])
            self.assertEqual(10,kwargs["timeout"])
            return subprocess.CompletedProcess(args,0,stdout="\n".join(k+"="+v for k,v in fields.items()).encode())
        self.assertTrue(systemd_scope(units,{"INVOCATION_ID":inv},run))
        fields["SubState"]="running"
        with self.assertRaises(ValueError):systemd_scope(units,{"INVOCATION_ID":inv},run)


class Reader:
    def __init__(self,archives):self.archives=archives
    def get(self,source,sha):
        body=self.archives[source];return body if digest(body)==sha else None


class StableHostTickTests(unittest.TestCase):
    def test_no_request_checks_exact_initial_source_without_stopping_ordinary_health(self):
        with tempfile.TemporaryDirectory() as temp:
            root,units,archives,plan=setup(temp);expected,running=enroll(root,units,archives[SOURCE])
            store=Store();obs=lambda _:(_ for _ in ()).throw(AssertionError("ordinary health remains independent"))
            self.assertEqual("no-request",host_tick(root,units,running,"fictional-token",lambda:NOW,lambda:True,
                   service=lambda *_:True,observer=obs,mailbox=lambda _:store,reader=lambda _:Reader(archives)))
            self.assertEqual(expected["initialVersion"],store.enrollment(SOURCE)["initialVersion"])
            self.assertEqual(1,len(store.writes))
            self.assertEqual("no-request",host_tick(root,units,running,"fictional-token",lambda:NOW,lambda:True,
                   service=lambda *_:True,observer=obs,mailbox=lambda _:store,reader=lambda _:Reader(archives)))
            self.assertEqual(1,len(store.writes))

    def test_terminal_guardian_reopens_actual_link_and_journal_with_running_health(self):
        with tempfile.TemporaryDirectory() as temp:
            root,units,archives,plan=setup(temp);expected,running=enroll(root,units,archives[SOURCE])
            j=LocalJournal(root,plan["requestId"])
            def process(args,**opts):
                v=plan["candidate"]
                result={"schema":1,"requestId":plan["requestId"],"source":v["source"],"manifestSha256":v["manifestSha256"],
                        "health":HEALTH,"readOnly":True,"providerContact":False,"mutations":0}
                return subprocess.CompletedProcess(args,0,stdout=json.dumps(result).encode())
            p=LocalPort(root,units,plan,archives,lambda _:HEALTH,lambda:True,lambda:True,run=process,minimum_free=0)
            result=guard(j,p,plan,lambda:NOW,apply=True)
            store=Store();store.publish(compact(plan),NOW);store.report(plan,result,NOW);writes=store.writes[:]
            active={**HEALTH,"observedRunningPods":1,"allOwnedPodsStopped":False,"graphFreeBytes":1}
            self.assertEqual("already-verified",host_tick(root,units,running,"fictional-token",lambda:NOW,lambda:True,
                    service=lambda *_:True,observer=lambda _:active,mailbox=lambda _:store,reader=lambda _:Reader(archives)))
            self.assertEqual(writes,store.writes);self.assertEqual(root/plan["candidate"]["source"],(root/"current").resolve())

if __name__=="__main__":unittest.main()
