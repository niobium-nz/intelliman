"""Fixed stable TEST guardian pre-start. No account, provider or relay action."""
from datetime import datetime,timezone
import http.client
import os
from pathlib import Path
import pwd
import subprocess
import sys

HERE=Path(__file__).resolve().parent
CI=HERE.parents[1]/"ci"
sys.path.insert(0,str(CI));sys.path.insert(0,str(HERE))

from edge_control_host import exchange,inspect
from native_health_guardian_enrollment import checked_enrollment,systemd_scope,exclusive
from native_health_guardian_local import LocalJournal,LocalPort,rollback_origin
from native_health_guardian_mailbox import TransitionMailbox,read_request,tick,FINAL
from native_health_transition_guard import guard,verify_terminal_custody
from native_health_package_store import PackageReader
from package_native_health import _active,_version,require


def host_tick(root,units,running,token,now,lock,*,enrollment=checked_enrollment,
              service=systemd_scope,observer=inspect,mailbox=TransitionMailbox,reader=PackageReader):
    root,units,running=Path(root),Path(units),Path(running)
    enrolled,initial_body=enrollment(root,units,running)
    require(service(units,os.environ) is True and lock() is True)
    store=mailbox(token);packages=reader(token)
    def trusted():
        current,body=enrollment(root,units,running)
        return current==enrolled and body==initial_body and service(units,os.environ) is True and lock() is True

    def port_for(plan,fresh):
        if plan["rollbackOfRequest"] is not None:
            original,_=rollback_origin(root,plan)
            witnessed=store.terminal(original)
            require(witnessed is not None and witnessed["result"]==LocalJournal(root,original["requestId"]).get("complete"))
        archives={}
        for name in ("prior","candidate"):
            v=plan[name]
            body=packages.get(v["source"],v["packageSha256"])
            require(body is not None)
            archives[v["source"]]=body
        require(fresh() and trusted())
        return LocalPort(root,units,plan,archives,observer,lambda:trusted() and fresh(),lock)

    pointer=store.get_request()
    if pointer is None:
        # Only the explicitly enrolled initial version may own current if
        # no transition pointer exists. No new source inferred from a link.
        v=enrolled["initialVersion"]
        require(trusted() and _active(root,os.getuid())==v["source"]
                and _version(root,(v["source"],v["packageSha256"],initial_body),os.getuid())[0]==v)
        # One immutable metadata-only enrollment receipt binds the exact
        # bootstrap fingerprint to its source. No change requested: preserve
        # ordinary health visibility even for running or low-capacity pods.
        require(store.get_request() is None and trusted())
        store.attest_enrollment(v,now())
        return "no-request"
    plan=read_request(pointer[0])
    def fresh():
        after=store.get_request()
        return after is not None and after[0]==pointer[0]
    final=store.terminal(plan)
    if final is not None:
        # A terminal hosted receipt alone cannot be used as an active
        # version proof. Independently reopen the exact local journal/link.
        p=port_for(plan,fresh);j=LocalJournal(root,plan["requestId"])
        wanted=final["result"]
        require(verify_terminal_custody(j,p,plan,wanted)==wanted)
        require(fresh() and trusted())
        return "already-verified"

    def controller(request,clock,is_fresh):
        require(request==plan and fresh() and is_fresh())
        p=port_for(request,lambda:fresh() and is_fresh())
        j=LocalJournal(root,request["requestId"])
        return guard(j,p,request,clock,apply=True)

    status=tick(store,now,controller)
    require(fresh() and trusted())
    return status


def main():
    require(sys.argv[1:]==["TEST"] and sys.platform=="linux" and os.getuid()>0
            and pwd.getpwuid(os.getuid()).pw_name=="intelliman-test" and Path.home()==Path("/home/intelliman-test"))
    home=Path.home();root=home/".local/share/intelliman-native-health";units=home/".config/systemd/user"
    running=HERE.parents[2]
    # Check exact stable enrollment and active systemd pre-start before using
    # the local storage-only assertion. Never copy or log the assertion/token.
    checked_enrollment(root,units,running);require(systemd_scope(units,os.environ))
    raw=sys.stdin.buffer.read(32769);require(0<len(raw)<=32768)
    with exclusive(root) as lock:
        token=exchange("TEST",raw)
        status=host_tick(root,units,running,token,lambda:datetime.now(timezone.utc),lock)
    print("Native TEST guardian: "+status,flush=True)
    # Only known correct/unchanged current permits the ordinary health
    # service's next version-selected ExecStart. Unknown candidate/rollback
    # stops this cycle; the stable guardian remains the next pre-start.
    return 0 if status in FINAL+("no-request","already-verified") else 2


if __name__=="__main__":
    try:sys.exit(main())
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,http.client.HTTPException,subprocess.SubprocessError):
        sys.exit("Native TEST guardian ownership or transition unconfirmed; ordinary selected controller held.")
