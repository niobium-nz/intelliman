"""Exact one-time owner-local TEST guardian enrollment entry point.

Not a routine workflow or generic runner. Run only from independently
authenticated checked source with exact locally supplied prior/candidate
archives and historical source declaration. The native TEST operator
must be stopped and identified; no Mac development, account, provider,
secret, volume or other service action.
"""
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
CI=HERE.parents[1]/"ci"
sys.path.insert(0,str(CI));sys.path.insert(0,str(HERE))

from native_edge_health import inspect as native_inspect
from edge_control import checked_health
from prepared_routing import unique
from native_health_guardian_bootstrap import BootstrapFiles,bootstrap_install,bootstrap_inspect,bootstrap_restore,bootstrap_stop_for_restore
from native_health_guardian_enrollment import SERVICE,TIMER,DROPIN,exclusive
from native_health_transition_guard import version,FLOOR
from package_native_health import _owner_bytes,canonical,digest,MAX_FILE,MAX_TOTAL,private_dir,require


class SystemdBootstrapPort:
    def __init__(self,files,*,run=subprocess.run,observe=native_inspect,clock=time.monotonic,sleep=time.sleep):
        self.files=files;self.run=run;self.observe=observe;self.clock=clock;self.sleep=sleep

    def owner_verified(self):
        home=Path.home()
        return (sys.platform=="linux" and os.getuid()>0 and pwd.getpwuid(os.getuid()).pw_name=="intelliman-test"
                and home==Path("/home/intelliman-test") and self.files.root==home/".local/share/intelliman-native-health"
                and self.files.units==home/".config/systemd/user")

    def health(self):return checked_health(self.observe("TEST"),"TEST")

    def command(self,words,timeout=15):
        try:
            return self.run(["/usr/bin/systemctl","--user",*words],stdin=subprocess.DEVNULL,capture_output=True,
                            check=False,timeout=timeout,env={k:os.environ[k] for k in
                            ("HOME","PATH","XDG_RUNTIME_DIR","DBUS_SESSION_BUS_ADDRESS") if k in os.environ})
        except (OSError,subprocess.SubprocessError):raise RuntimeError("Exact TEST health systemd response unconfirmed.") from None

    def show(self,unit):
        require(unit in (SERVICE,TIMER))
        names=("FragmentPath","DropInPaths","LoadState","ActiveState")+(("MainPID","ControlPID") if unit==SERVICE else ())
        result=self.command(["show",unit,"--no-pager","--property="+",".join(names)])
        require(result.returncode==0 and 0<len(result.stdout)<=8192)
        rows=[line.split("=",1) for line in result.stdout.decode("utf-8").splitlines()]
        require(len(rows)==len(names) and all(len(x)==2 for x in rows))
        data=dict(rows)
        require(set(data)==set(names) and data["FragmentPath"]==str(self.files.units/unit) and data["LoadState"]=="loaded")
        return data

    def system(self):
        t,s=self.show(TIMER),self.show(SERVICE)
        require(t["DropInPaths"]=="" and s["DropInPaths"] in ("",str(self.files.units/DROPIN)))
        state=s["ActiveState"]
        require(all(re.fullmatch(r"0|[1-9][0-9]{0,9}",s[key]) for key in ("MainPID","ControlPID")))
        quiet=s["MainPID"]==s["ControlPID"]=="0"
        if state=="inactive":require(quiet)
        if state=="failed" and quiet:state="failed-stopped"
        return {"timer":t["ActiveState"],"service":state,
                "effective":"guardian" if s["DropInPaths"] else "base"}

    def operation(self,command):
        require(command in (["stop",TIMER],["start",TIMER],["daemon-reload"]))
        result=self.command(command,timeout=25)
        if result.returncode!=0:raise RuntimeError("Exact TEST health systemd operation unconfirmed.")

    def stop_timer(self):self.operation(["stop",TIMER])
    def start_timer(self):self.operation(["start",TIMER])
    def reload(self):self.operation(["daemon-reload"])

    def await_quiet(self):
        deadline=self.clock()+150
        while self.clock()<deadline:
            state=self.system()
            if state["timer"]=="inactive" and state["service"] in ("inactive","failed-stopped"):return state
            self.sleep(2)
        return self.system()

    def proof_path(self,v):
        require(v==self.files.plan["candidate"] and self.files.current()==v)
        entry=self.files.root/v["source"]/"scripts/direct/edge/health_issuer.py"
        require(entry.resolve(strict=True)==entry and entry.is_file())
        request="g-"+self.files.plan["bootstrapId"][2:]
        return entry,request

    def proofs_stopped(self):
        # Query only the dedicated operator's one exact self-check command.
        # No other process arguments or user data enter the result.
        v=self.files.plan["candidate"];entry=self.files.root/v["source"]/"scripts/direct/edge/health_issuer.py"
        request="g-"+self.files.plan["bootstrapId"][2:]
        command=re.escape(str(entry))+" TEST --verify-controller "+request+"$"
        try:
            r=self.run(["/usr/bin/pgrep","--uid",str(os.getuid()),"--full","--",command],
                       stdin=subprocess.DEVNULL,capture_output=True,timeout=10,check=False)
        except (OSError,subprocess.SubprocessError):return False
        return r.returncode==1 and r.stdout==b""

    def prove(self,v,bootstrap_id):
        require(bootstrap_id==self.files.plan["bootstrapId"] and self.owner_verified()
                and self.system()=={"timer":"inactive","service":"inactive","effective":"base"})
        entry,request=self.proof_path(v)
        result={"version":v,"status":"unconfirmed","processExited":False}
        try:
            p=self.run(["/usr/bin/python3","-I","-B",str(entry),"TEST","--verify-controller",request],
                       stdin=subprocess.DEVNULL,capture_output=True,timeout=45,check=False,
                       env={k:os.environ[k] for k in ("HOME","PATH","XDG_RUNTIME_DIR") if k in os.environ})
        except (OSError,subprocess.SubprocessError):return result
        result["processExited"]=True
        require(self.files.current()==v and self.proofs_stopped())
        if p.returncode>0:return {**result,"status":"failed"}
        if p.returncode!=0 or not 0<len(p.stdout)<=MAX_FILE:return result
        try:
            data=json.loads(p.stdout,object_pairs_hook=unique)
            require(isinstance(data,dict) and set(data)=={"schema","requestId","source","manifestSha256","health",
                                                                  "readOnly","providerContact","mutations"}
                    and type(data["schema"]) is int and data["schema"]==1 and data["requestId"]==request
                    and data["source"]==v["source"] and data["manifestSha256"]==v["manifestSha256"]
                    and data["readOnly"] is True and data["providerContact"] is False and type(data["mutations"]) is int
                    and data["mutations"]==0)
            h=checked_health(data["health"],"TEST")
            require(h["allOwnedPodsStopped"] and h["additionalPodCount"]==0 and h["graphFreeBytes"]>=FLOOR)
        except (ValueError,TypeError,KeyError):return result
        return {**result,"status":"passed"}


def selection(root,units):
    # Fixed owner-only offline input. The operator-side exact GitHub
    # source/artifact verification supplies these values, not a remote
    # mailbox or user-input shell/path. The local verifier independently
    # reopens both immutable installed/candidate source archives.
    uid=os.getuid();directory=root/"bootstrap-input";private_dir(directory,uid)
    raw=_owner_bytes(directory/"selection.json",uid,MAX_FILE);data=json.loads(raw,object_pairs_hook=unique)
    require(isinstance(data,dict) and set(data)=={"schema","environment","run","prior","candidate","priorDefinitionSha256"}
            and type(data["schema"]) is int and data["schema"]==1 and data["environment"]=="TEST" and canonical(data)==raw)
    prior,candidate=version(data["prior"]),version(data["candidate"])
    old=_owner_bytes(directory/(prior["source"]+".tar.gz"),uid,MAX_TOTAL)
    new=_owner_bytes(directory/(candidate["source"]+".tar.gz"),uid,MAX_TOTAL)
    definition=_owner_bytes(directory/"prior-definition.py",uid,MAX_FILE)
    require(digest(definition)==data["priorDefinitionSha256"])
    return BootstrapFiles(root,units,data["run"],prior,candidate,old,new,prior_definition=definition)


def main():
    require(sys.argv[1:] in (["inspect"],["install"],["restore"]) and sys.platform=="linux" and os.getuid()>0
            and pwd.getpwuid(os.getuid()).pw_name=="intelliman-test" and Path.home()==Path("/home/intelliman-test"))
    home=Path.home();root=home/".local/share/intelliman-native-health";units=home/".config/systemd/user"
    files=selection(root,units);port=SystemdBootstrapPort(files)
    require(port.owner_verified())
    action=sys.argv[1]
    if action=="inspect":
        print(json.dumps(bootstrap_inspect(files,port),sort_keys=True));return 0
    with exclusive(root) as locked:
        require(locked())
        if action=="install":result=bootstrap_install(files,port)
        elif port.system()["timer"]=="active":result=bootstrap_stop_for_restore(files,port)
        else:result=bootstrap_restore(files,port)
        require(locked())
    print(json.dumps(result,sort_keys=True),flush=True)
    # Local success is still subject to the independent hosted health
    # readback. A held/unconfirmed result is not a successful enrollment.
    return 0 if (action=="install" and result["complete"] or action=="restore" and result["restored"]) else 2


if __name__=="__main__":
    try:sys.exit(main())
    except (ValueError,TypeError,KeyError,OSError,RuntimeError,subprocess.SubprocessError):
        sys.exit("STOP - exact native TEST guardian bootstrap or restoration unconfirmed. Inspect; never repeat an uncertain mutation.")
