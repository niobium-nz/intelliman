"""Independent source-only stable guardian enrollment verification.

No install, unit edit or daemon reload is exposed here. The one-time
enrollment must independently authenticate the exact checked guardian
archive, preserve the base service/timer, and retain the prior active
controller. Ordinary update requests never modify this enrollment.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess

from native_health_transition_guard import version
from package_native_health import (_owner_bytes,_version,canonical,digest,MAX_FILE,MAX_TOTAL,
                                   private_dir,require,UNITS)

SERVICE="intelliman-native-health-test.service"
TIMER="intelliman-native-health-test.timer"
DROPIN=SERVICE+".d/guardian.conf"
ENROLLMENT="guardian-enrollment.json"
SOURCE=re.compile(r"[a-f0-9]{40}")


def dropin(source):
    require(isinstance(source,str) and SOURCE.fullmatch(source))
    return ("[Service]\n# Stable checked TEST controller transition guardian.\n"
            "ExecStartPre=/usr/bin/python3 -I -B %h/.local/share/intelliman-native-health/guardian/"
            +source+"/scripts/direct/edge/health_issuer.py TEST --guardian-mailbox\n"
            "TimeoutStartSec=270\n").encode("ascii")


def checked_enrollment(root,units,running,*,uid=None):
    root,units,running=Path(root),Path(units),Path(running)
    uid=os.getuid() if uid is None else uid
    require(type(uid) is int and uid>0 and uid==os.getuid())
    private_dir(root,uid);private_dir(root/"guardian",uid)
    raw=_owner_bytes(root/ENROLLMENT,uid,MAX_FILE)
    enrolled=json.loads(raw)
    require(isinstance(enrolled,dict) and set(enrolled)=={"schema","environment","initialVersion","guardianVersion",
                                                         "baseUnits","dropinSha256"}
            and type(enrolled["schema"]) is int and enrolled["schema"]==1 and enrolled["environment"]=="TEST"
            and canonical(enrolled)==raw)
    initial,stable=version(enrolled["initialVersion"]),version(enrolled["guardianVersion"])
    # At the separately verified bootstrap both stable and active copies
    # are the same compatible checked version. Later only active changes.
    require(initial==stable and running==root/"guardian"/stable["source"])
    body=_owner_bytes(root/"guardian"/(stable["source"]+".tar.gz"),uid,MAX_TOTAL)
    found,files=_version(root/"guardian",(stable["source"],stable["packageSha256"],body),uid)
    require(found==stable and isinstance(enrolled["baseUnits"],dict)
            and set(enrolled["baseUnits"])=={SERVICE,TIMER}
            and units.is_absolute() and units.resolve(strict=True)==units)
    for name in UNITS:
        basename=Path(name).name
        actual=_owner_bytes(units/basename,uid,MAX_FILE)
        require(basename in enrolled["baseUnits"] and actual==files[name]
                and digest(actual)==enrolled["baseUnits"][basename])
    private_dir(units/(SERVICE+".d"),uid)
    require({p.name for p in (units/(SERVICE+".d")).iterdir()}=={"guardian.conf"})
    data=_owner_bytes(units/DROPIN,uid,MAX_FILE)
    require(data==dropin(stable["source"]) and digest(data)==enrolled["dropinSha256"])
    return enrolled,body


def systemd_scope(units,env,run=subprocess.run):
    """Only metadata of the running dedicated TEST service, not other units."""
    units=Path(units);invocation=env.get("INVOCATION_ID")
    require(isinstance(invocation,str) and re.fullmatch(r"[a-f0-9]{32}",invocation))
    fields=("FragmentPath","DropInPaths","LoadState","ActiveState","SubState","InvocationID")
    result=run(["/usr/bin/systemctl","--user","show",SERVICE,"--no-pager",
                "--property="+",".join(fields)],stdin=subprocess.DEVNULL,capture_output=True,
               check=False,timeout=10,env={k:env[k] for k in ("HOME","PATH","XDG_RUNTIME_DIR","DBUS_SESSION_BUS_ADDRESS") if k in env})
    require(result.returncode==0 and 0<len(result.stdout)<=8192)
    rows=[line.split("=",1) for line in result.stdout.decode("utf-8").splitlines()]
    require(all(len(row)==2 for row in rows) and len(rows)==len(fields))
    observed=dict(rows)
    require(set(observed)==set(fields) and observed=={"FragmentPath":str(units/SERVICE),
            "DropInPaths":str(units/DROPIN),"LoadState":"loaded","ActiveState":"activating",
            "SubState":"start-pre","InvocationID":invocation})
    return True


@contextmanager
def exclusive(root):
    """Single fixed owner-local lifecycle lock held for the entire pre-start."""
    root=Path(root);uid=os.getuid();require(uid>0)
    private_dir(root,uid)
    path=root/"guardian-transition.lock"
    fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    active=False
    try:
        info=os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid==uid and stat.S_IMODE(info.st_mode)==0o600
                and path.resolve(strict=True)==path)
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        active=True
        def held():
            current=path.stat()
            return active and path.resolve(strict=True)==path and not path.is_symlink() and (current.st_dev,current.st_ino)==(info.st_dev,info.st_ino)
        yield held
    finally:
        active=False
        os.close(fd)
