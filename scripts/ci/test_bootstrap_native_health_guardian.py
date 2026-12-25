from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

EDGE=Path(__file__).resolve().parents[1]/"direct/edge"
sys.path.insert(0,str(EDGE))
from bootstrap_native_health_guardian import SystemdBootstrapPort
from native_health_guardian_enrollment import SERVICE,TIMER,DROPIN
from test_native_health_guardian_bootstrap import setup


class SystemdPortTests(unittest.TestCase):
    def test_fixed_systemd_own_unit_commands_and_quiet_failed_state(self):
        with tempfile.TemporaryDirectory() as temp:
            files=setup(temp);calls=[]
            def run(args,**kw):
                calls.append(args)
                if args[2]=="show":
                    unit=args[3]
                    fields={"FragmentPath":str(files.units/unit),"DropInPaths":str(files.units/DROPIN) if unit==SERVICE else "",
                            "LoadState":"loaded","ActiveState":"failed" if unit==SERVICE else "inactive"}
                    if unit==SERVICE:fields.update(MainPID="0",ControlPID="0")
                    return subprocess.CompletedProcess(args,0,stdout="\n".join(k+"="+v for k,v in fields.items()).encode())
                return subprocess.CompletedProcess(args,0,stdout=b"")
            p=SystemdBootstrapPort(files,run=run)
            self.assertEqual({"timer":"inactive","service":"failed-stopped","effective":"guardian"},p.system())
            p.stop_timer();p.reload();p.start_timer()
            self.assertEqual([["/usr/bin/systemctl","--user","stop",TIMER],
                              ["/usr/bin/systemctl","--user","daemon-reload"],
                              ["/usr/bin/systemctl","--user","start",TIMER]],calls[-3:])
            with self.assertRaises(ValueError):p.operation(["stop","other.service"])
            with self.assertRaises(ValueError):p.show("other.service")
            self.assertEqual(5,len(calls))

    def test_foreign_effective_dropin_main_pid_or_other_unit_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            files=setup(temp)
            fields={"FragmentPath":str(files.units/SERVICE),"DropInPaths":"/foreign","LoadState":"loaded",
                    "ActiveState":"inactive","MainPID":"0","ControlPID":"0"}
            def run(args,**kw):
                unit=args[3];d=fields if unit==SERVICE else {"FragmentPath":str(files.units/TIMER),
                      "DropInPaths":"","LoadState":"loaded","ActiveState":"inactive"}
                return subprocess.CompletedProcess(args,0,stdout="\n".join(k+"="+v for k,v in d.items()).encode())
            p=SystemdBootstrapPort(files,run=run)
            with self.assertRaises(ValueError):p.system()
            fields["DropInPaths"]="";fields["MainPID"]="123"
            with self.assertRaises(ValueError):p.system()

    def test_only_exact_candidate_selfcheck_process_probe(self):
        with tempfile.TemporaryDirectory() as temp:
            files=setup(temp);calls=[]
            def run(args,**kw):
                calls.append(args)
                return subprocess.CompletedProcess(args,1,stdout=b"")
            p=SystemdBootstrapPort(files,run=run)
            self.assertTrue(p.proofs_stopped())
            self.assertEqual(["/usr/bin/pgrep","--uid",str(os.getuid()),"--full","--"],calls[0][:5])
            self.assertIn("health_issuer",calls[0][-1])
            self.assertIn(files.plan["bootstrapId"][2:],calls[0][-1])
            p.run=lambda *a,**kw:subprocess.CompletedProcess([],0,stdout=b"123\n")
            self.assertFalse(p.proofs_stopped())

if __name__=="__main__":unittest.main()
