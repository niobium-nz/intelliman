from datetime import datetime,timezone
import gzip
import io
from pathlib import Path
import tarfile
import tempfile
import unittest

from native_health_guardian_bootstrap import BootstrapFiles,bootstrap_install,bootstrap_inspect,bootstrap_stop_for_restore,historical_files
from package_native_health import FILES,MANIFEST,UNITS,canonical,digest,checked_files
from test_package_native_health import package,SOURCE
from test_native_health_guardian_local import HEALTH

NEXT="b"*40
DEFINITION="scripts/ci/package_native_health.py"

def old_package(*,tamper=False,embedded=True):
    # A real historical literal subset rather than executing old code.
    names=tuple(n for n in FILES if "guardian" not in n and "transition_guard" not in n)
    if not embedded:names=tuple(n for n in names if n!=DEFINITION)
    files={name:("fictional source "+name).encode() for name in names}
    definition=("FILES = "+repr(names)+"\n").encode()
    if tamper:definition+=b"FILES = ('foreign',)\n"
    if embedded:files[DEFINITION]=definition
    files[MANIFEST]=canonical({"schema":1,"source":SOURCE,
                   "files":{name:{"sha256":digest(data),"length":len(data)} for name,data in files.items()}})
    stream=io.BytesIO()
    with gzip.GzipFile(fileobj=stream,mode="wb",mtime=0,filename="") as z:
        with tarfile.open(fileobj=z,mode="w",format=tarfile.USTAR_FORMAT) as archive:
            for name,data in sorted(files.items()):
                member=tarfile.TarInfo(name);member.mode=0o644;member.size=len(data)
                archive.addfile(member,io.BytesIO(data))
    return stream.getvalue(),files,definition

def setup(directory):
    root=Path(directory)/"health";root.mkdir(mode=0o700)
    units=Path(directory)/"units";units.mkdir(mode=0o700)
    old,contents,definition=old_package(embedded=False);new=package(source=NEXT)
    target=root/SOURCE;target.mkdir(mode=0o700)
    for name,body in contents.items():
        path=target/name
        path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        path.write_bytes(body);path.chmod(0o600)
        if name in UNITS:
            unit=units/Path(name).name;unit.write_bytes(body);unit.chmod(0o600)
    for path in target.rglob("*"):
        if path.is_dir():path.chmod(0o700)
    (root/"current").symlink_to(target,target_is_directory=True)
    prior={"source":SOURCE,"packageSha256":digest(old),"manifestSha256":digest(contents[MANIFEST])}
    candidate={"source":NEXT,"packageSha256":digest(new),"manifestSha256":digest(checked_files(new,NEXT,digest(new))[MANIFEST])}
    return BootstrapFiles(root,units,"123",prior,candidate,old,new,prior_definition=definition,minimum_free=0)

class FakePort:
    def __init__(self,files):
        self.files=files;self.h=HEALTH.copy();self.timer="active";self.service="inactive";self.effective="base"
        self.actions=[];self.status="passed";self.reload_failure=False;self.lost_stop=False
    def owner_verified(self):return True
    def health(self):return self.h
    def system(self):return {"timer":self.timer,"service":self.service,"effective":self.effective}
    def stop_timer(self):
        self.actions.append("stop-timer");self.timer="inactive"
        if self.lost_stop:raise OSError("lost stop")
    def await_quiet(self):return self.system()
    def start_timer(self):self.actions.append("start-timer");self.timer="active"
    def reload(self):
        self.actions.append("reload")
        if not self.reload_failure:self.effective="guardian" if self.files.owned_enrollment()==(True,True) else "base"
    def proof_stopped(self):return self.status!="unconfirmed"
    def proofs_stopped(self):return self.proof_stopped()
    def prove(self,v,b):
        self.actions.append("proof")
        return {"version":v,"status":self.status,"processExited":self.proof_stopped()}

class BootstrapTests(unittest.TestCase):
    def test_historical_subset_exact_literal_and_duplicate_assignment_refused(self):
        valid,files,definition=old_package()
        self.assertEqual(files,historical_files(valid,SOURCE,digest(valid)))
        invalid,_,_=old_package(tamper=True)
        with self.assertRaises(ValueError):historical_files(invalid,SOURCE,digest(invalid))
        with self.assertRaises(ValueError):historical_files(valid,SOURCE,"f"*64)
        external,files,definition=old_package(embedded=False)
        with self.assertRaises(ValueError):historical_files(external,SOURCE,digest(external))
        self.assertEqual(files,historical_files(external,SOURCE,digest(external),definition))
        with self.assertRaises(ValueError):historical_files(external,SOURCE,digest(external),definition+b"FILES=()")

    def test_actual_files_stable_and_active_enrollment_with_fictional_systemd(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=setup(tmp);p=FakePort(f);p.lost_stop=True
            before={x.name:x.read_bytes() for x in f.units.iterdir()}
            self.assertEqual("active",bootstrap_inspect(f,p)["timer"])
            self.assertFalse(f.history.exists())
            result=bootstrap_install(f,p)
            self.assertTrue(result["complete"]);self.assertFalse(result["restored"])
            self.assertEqual(NEXT,result["current"]["source"])
            self.assertEqual(["stop-timer","proof","reload","start-timer"],p.actions)
            self.assertEqual(before,{x.name:x.read_bytes() for x in f.units.iterdir() if x.is_file()})
            self.assertTrue((f.root/SOURCE).is_dir() and (f.root/NEXT).is_dir() and (f.root/"guardian"/NEXT).is_dir())
            with self.assertRaises(ValueError):bootstrap_install(f,p)
            self.assertEqual(["stop-timer","proof","reload","start-timer"],p.actions)

    def test_explicit_restore_of_completed_bootstrap_with_failed_but_stopped_health(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=setup(tmp);p=FakePort(f)
            self.assertTrue(bootstrap_install(f,p)["complete"])
            p.service="failed-stopped"
            result=bootstrap_stop_for_restore(f,p)
            self.assertTrue(result["restored"]);self.assertEqual(SOURCE,result["current"]["source"])
            self.assertTrue(bootstrap_inspect(f,p)["restored"]);self.assertFalse(bootstrap_inspect(f,p)["complete"])
            self.assertEqual(["stop-timer","proof","reload","start-timer","stop-timer","reload","start-timer"],p.actions)
            with self.assertRaises(ValueError):bootstrap_stop_for_restore(f,p)

    def test_known_candidate_failure_restores_exact_old_pointer_and_timer_no_dropin(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=setup(tmp);p=FakePort(f);p.status="failed"
            result=bootstrap_install(f,p)
            self.assertTrue(result["restored"]);self.assertEqual(SOURCE,result["current"]["source"])
            self.assertEqual(["stop-timer","proof","start-timer"],p.actions)
            self.assertEqual((False,False),f.owned_enrollment())
            self.assertTrue((f.root/NEXT).is_dir() and (f.root/"guardian"/NEXT).is_dir())
            self.assertEqual("active",p.timer)

    def test_unknown_proof_holds_timer_and_exact_pointer_never_repeats(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=setup(tmp);p=FakePort(f);p.status="unconfirmed"
            result=bootstrap_install(f,p)
            self.assertFalse(result["restored"] or result["complete"])
            self.assertEqual("inactive",p.timer);self.assertEqual(NEXT,result["current"]["source"])
            with self.assertRaises(ValueError):bootstrap_install(f,p)
            self.assertEqual(["stop-timer","proof"],p.actions)

    def test_exact_partial_guardian_reload_failure_restores_and_preserves_owned_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=setup(tmp);p=FakePort(f);p.reload_failure=True
            result=bootstrap_install(f,p)
            self.assertTrue(result["restored"]);self.assertEqual(SOURCE,result["current"]["source"])
            self.assertEqual((False,False),f.owned_enrollment())
            self.assertTrue((f.journal/"retired-enrollment.bytes.json").is_file() and (f.journal/"retired-guardian.conf").is_file())
            self.assertEqual(["stop-timer","proof","reload","reload","start-timer"],p.actions)

    def test_foreign_dropin_active_graph_or_tampered_old_source_refused_before_timer_action(self):
        for condition in ("dropin","health","source"):
            with tempfile.TemporaryDirectory() as tmp:
                f=setup(tmp);p=FakePort(f)
                if condition=="dropin":
                    d=f.units/"intelliman-native-health-test.service.d";d.mkdir(mode=0o700)
                    (d/"foreign.conf").write_text("preserve")
                elif condition=="health":
                    p.h.update(observedRunningPods=1,allOwnedPodsStopped=False)
                else:
                    path=f.root/SOURCE/UNITS[0];path.write_bytes(b"tampered")
                with self.assertRaises(ValueError):bootstrap_install(f,p)
                self.assertEqual([],p.actions)
                self.assertEqual(f.root/SOURCE,(f.root/"current").resolve())

if __name__=="__main__":unittest.main()
