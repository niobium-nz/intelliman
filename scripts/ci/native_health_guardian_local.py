"""Fixed owner-local portion of the stable TEST health guardian (#176).

This module remains source-only until the separate immutable guardian
launcher, native unit/lock enrollment and hosted request adapter are
independently verified. It does not install a unit or accept remote commands.
"""
import json
import os
from pathlib import Path
import re
import subprocess

from edge_control import checked_health
from prepared_routing import unique
from native_health_transition_guard import EVENTS, checked_plan, FLOOR, version, outcome, proof
from package_native_health import (_active, _fsync_dir, _owner_bytes, _record, _version,
                                   canonical, change_current, MAX_FILE, private_dir, require,
                                   transition_id, UNITS)

ID=re.compile(r"g-[a-f0-9]{64}")


def existing_dir(path,uid):
    if not path.exists() and not path.is_symlink():return False
    private_dir(path,uid);return True


class LocalJournal:
    """Only one exact request's append-only, owner-local transition events."""
    def __init__(self,root,request):
        self.root=Path(root);self.uid=os.getuid()
        require(self.uid>0 and isinstance(request,str) and ID.fullmatch(request))
        private_dir(self.root,self.uid)
        self.parent=self.root/"guardian-transitions"
        self.directory=self.parent/request

    def ready(self,create=False):
        for path in (self.parent,self.directory):
            if not existing_dir(path,self.uid):
                if not create:return False
                path.mkdir(mode=0o700);private_dir(path,self.uid);_fsync_dir(path.parent)
        return True

    def path(self,event):
        require(event in EVENTS)
        return self.directory/(event+".json")

    def get(self,event):
        path=self.path(event)
        if not self.ready() or not path.exists() and not path.is_symlink():return None
        raw=_owner_bytes(path,self.uid,MAX_FILE)
        value=json.loads(raw)
        require(isinstance(value,dict) and canonical(value)==raw)
        return value

    def create(self,event,value):
        path=self.path(event);require(isinstance(value,dict))
        raw=canonical(value);require(0<len(raw)<=MAX_FILE)
        self.ready(create=True)
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"wb") as stream:
            os.fchmod(stream.fileno(),0o600)
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        _fsync_dir(self.directory)


def local_transition(root,plan,rollback_of=None,*,explicit_origin=None):
    """Independent exact historical transition intent; no change_current call."""
    plan=checked_plan(plan);root=Path(root);uid=os.getuid()
    require(uid>0);private_dir(root,uid)
    prior,candidate=plan["prior"],plan["candidate"]
    require((explicit_origin is None)==(plan["rollbackOfRequest"] is None))
    if rollback_of is None:before,after=prior,candidate
    else:
        require(explicit_origin is None)
        original=local_transition(root,plan)
        require(original["transitionId"]==rollback_of)
        before,after=candidate,prior
    ref=explicit_origin if explicit_origin is not None else rollback_of
    local={"schema":1,"operation":"switch" if ref is None else "rollback","environment":"TEST",
           "run":plan["run"],"prior":before,"candidate":after,"rollbackOf":ref}
    record=transition_id(local)
    directory=root/"transitions";private_dir(directory,uid)
    require(_record(directory,record,uid)==local)
    return {"transitionId":record,"operation":local["operation"],"current":after,"previous":before,
            "rollbackOf":ref,"unitChanged":False,"runtimeActivated":False}


def rollback_origin(root,plan):
    plan=checked_plan(plan);ref=plan["rollbackOfRequest"]
    require(isinstance(ref,str) and ID.fullmatch(ref))
    journal=LocalJournal(root,ref);original=checked_plan(journal.get("intent"))
    require(original["requestId"]==ref and original["rollbackOfRequest"] is None
            and original["candidate"]==plan["prior"] and original["prior"]==plan["candidate"]
            and journal.get("complete")==outcome(original,original["candidate"],"candidate-verified")
            and proof(journal.get("candidate-proof"),original,original["candidate"])["status"]=="passed"
            and all(journal.get(k) is None for k in ("rollback-intent","rollback","prior-proof")))
    evidence=local_transition(root,original)
    require(journal.get("switch")==evidence)
    return original,evidence["transitionId"]


class LocalPort:
    """Bind exact compatible, already staged archives to fixed local paths.

    Enrollment supplies the independently checked immutable guardian/lock
    functions, the exact system units and a stopped dual-graph observer.
    The sole subprocess path is the verified current version's fixed
    health self-check; no caller command, environment or path is accepted.
    """
    def __init__(self,root,units,plan,archives,observe,guardian,lock,*,run=subprocess.run,minimum_free=FLOOR):
        self.root,self.units=Path(root),Path(units)
        self.plan=checked_plan(plan);self.archives=archives;self.uid=os.getuid()
        self.observer,self.guardian,self.lock,self.run=observe,guardian,lock,run
        self.minimum_free=minimum_free
        require(self.uid>0 and set(archives)=={plan["prior"]["source"],plan["candidate"]["source"]}
                and type(minimum_free) is int and minimum_free>=0)
        private_dir(self.root,self.uid)

    def archive(self,target):
        target=version(target);require(target in (self.plan["prior"],self.plan["candidate"]))
        data=self.archives[target["source"]]
        require(isinstance(data,bytes))
        return target["source"],target["packageSha256"],data

    def verified_version(self,target):
        found,files=_version(self.root,self.archive(target),self.uid)
        require(found==target)
        # The installed fixed base units must still match both exact
        # compatible version packages. Bootstrap/drop-in verification is
        # the separately enrolled stable guardian's responsibility.
        for name in UNITS:
            require(files[name]==_owner_bytes(self.units/Path(name).name,self.uid,MAX_FILE))
        return found

    def observe(self):
        source=_active(self.root,self.uid)
        selected=next((x for x in (self.plan["prior"],self.plan["candidate"]) if x["source"]==source),None)
        require(selected is not None)
        return {"current":self.verified_version(selected),"health":checked_health(self.observer("TEST"),"TEST"),
                "guardianVerified":self.guardian() is True,"ownedLifecycleLock":self.lock() is True}

    def verify_context(self,plan):
        require(plan==self.plan and self.guardian() is True and self.lock() is True)
        observed=self.observe()
        h=observed["health"]
        require(h["allOwnedPodsStopped"] and h["additionalPodCount"]==0 and h["graphFreeBytes"]>=FLOOR)
        for name in ("prior","candidate"):self.verified_version(plan[name])
        return observed["current"]

    def explicit_rollback_origin(self,plan):
        require(plan==self.plan)
        return None if plan["rollbackOfRequest"] is None else rollback_origin(self.root,plan)[1]

    def switch_once(self,plan):
        require(self.verify_context(plan)==plan["prior"])
        return change_current(self.root,self.units,plan["run"],self.archive(plan["prior"]),
                              self.archive(plan["candidate"]),rollback_of=self.explicit_rollback_origin(plan),
                              minimum_free=self.minimum_free)

    def switch_evidence(self,plan):
        require(plan==self.plan)
        return local_transition(self.root,plan,explicit_origin=self.explicit_rollback_origin(plan))

    def rollback_once(self,plan,rollback_of):
        require(plan["rollbackOfRequest"] is None and self.verify_context(plan)==plan["candidate"]
                and self.switch_evidence(plan)["transitionId"]==rollback_of)
        return change_current(self.root,self.units,plan["run"],self.archive(plan["candidate"]),
                              self.archive(plan["prior"]),rollback_of=rollback_of,minimum_free=self.minimum_free)

    def rollback_evidence(self,plan,rollback_of):
        require(plan==self.plan)
        return local_transition(self.root,plan,rollback_of)

    def prove(self,plan,target):
        require(self.verify_context(plan)==target)
        # Resolve only the already independently verified regular source
        # file in the selected owner-private version. Never run from a
        # mutable current alias or execute a downloaded package directly.
        entry=self.root/target["source"]/"scripts/direct/edge/health_issuer.py"
        require(entry.resolve(strict=True)==entry and entry.is_file())
        args=["/usr/bin/python3","-I","-B",str(entry),"TEST","--verify-controller",plan["requestId"]]
        result={"requestId":plan["requestId"],"version":target,"status":"unconfirmed","processExited":False,
                "sourceVerified":True,"readOnly":True,"providerContact":False,"mutations":0}
        try:
            process=self.run(args,stdin=subprocess.DEVNULL,capture_output=True,timeout=45,
                             check=False,env={k:os.environ[k] for k in ("HOME","PATH","XDG_RUNTIME_DIR") if k in os.environ})
        except (OSError,subprocess.SubprocessError):return result
        require(self.verify_context(plan)==target)
        result["processExited"]=True
        if process.returncode>0:
            result["status"]="failed"
            return result
        if process.returncode!=0 or not isinstance(process.stdout,bytes) or not 0<len(process.stdout)<=MAX_FILE:
            return result
        try:
            observed=json.loads(process.stdout,object_pairs_hook=unique)
            require(isinstance(observed,dict) and set(observed)=={"schema","requestId","source","manifestSha256","health",
                                                                  "readOnly","providerContact","mutations"}
                    and type(observed["schema"]) is int and observed["schema"]==1
                    and observed["requestId"]==plan["requestId"] and observed["source"]==target["source"]
                    and observed["manifestSha256"]==target["manifestSha256"] and observed["readOnly"] is True
                    and observed["providerContact"] is False and type(observed["mutations"]) is int and observed["mutations"]==0)
            health=checked_health(observed["health"],"TEST")
            require(health["allOwnedPodsStopped"] and health["additionalPodCount"]==0 and health["graphFreeBytes"]>=FLOOR)
        except (ValueError,TypeError,KeyError):return result
        result["status"]="passed"
        return result
