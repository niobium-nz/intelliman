"""One-time TEST guardian bootstrap admission and local owned-file custody.

The old narrower health package is accepted only as the exact re-opened
historical installed prior archive, never for ordinary staging. Both input
archives must first be authenticated against their exact trusted GitHub
source by the operator-side release check. No credentials or session data
are involved. This module exposes source-only filesystem primitives; it
does not install/start/stop a real host service on import.
"""
import ast
import gzip
import io
import json
import os
from pathlib import Path
import re
import stat
import tarfile

from native_health_guardian_enrollment import checked_enrollment,dropin,SERVICE,TIMER,DROPIN,ENROLLMENT
from native_health_transition_guard import version,FLOOR
from package_native_health import (_active,_fsync_dir,_owner_bytes,_version,canonical,checked_files,digest,FILES,
                                   MANIFEST,MAX_FILE,MAX_TOTAL,private_dir,read_staged,require,stage,UNITS)

DEFINITION="scripts/ci/package_native_health.py"
SHA=re.compile(r"[a-f0-9]{40}")


def historical_files(body,source,sha,definition=None):
    require(isinstance(body,bytes) and 0<len(body)<=MAX_TOTAL and isinstance(source,str) and SHA.fullmatch(source)
            and digest(body)==sha)
    files={};total=0
    with tarfile.open(fileobj=io.BytesIO(body),mode="r:gz") as archive:
        for member in archive:
            require(member.name in set(FILES)|{MANIFEST} and member.name not in files and member.isfile()
                    and member.mode==0o644 and 0<member.size<=MAX_FILE)
            total+=member.size;require(total<=MAX_TOTAL)
            data=archive.extractfile(member).read(MAX_FILE+1);require(len(data)==member.size)
            files[member.name]=data
    require(MANIFEST in files)
    if DEFINITION in files:
        require(definition is None or definition==files[DEFINITION])
        definition=files[DEFINITION]
    # The first enrolled controller predates including its packaging file
    # in the archive. A separately authenticated exact historical raw Git
    # definition is mandatory in that case; parse it as data, never execute.
    require(isinstance(definition,bytes) and 0<len(definition)<=MAX_FILE)
    try:
        parsed=ast.parse(definition.decode("utf-8"))
        definitions=[x for x in parsed.body if isinstance(x,ast.Assign) and len(x.targets)==1
                     and isinstance(x.targets[0],ast.Name) and x.targets[0].id=="FILES"]
        stores=[x for x in ast.walk(parsed) if isinstance(x,ast.Name) and x.id=="FILES" and isinstance(x.ctx,ast.Store)]
        require(len(definitions)==len(stores)==1)
        names=ast.literal_eval(definitions[0].value)
    except (ValueError,TypeError,SyntaxError,UnicodeError,RecursionError):
        raise ValueError("Historical bootstrap archive declaration unverified.") from None
    require(type(names) is tuple and len(names)==len(set(names)) and all(type(k) is str and k in FILES for k in names)
            and set(UNITS).issubset(names) and set(files)==set(names)|{MANIFEST})
    manifest={"schema":1,"source":source,"files":{k:{"length":len(files[k]),"sha256":digest(files[k])} for k in names}}
    require(files[MANIFEST]==canonical(manifest))
    return files


def checked_archive(body,summary,*,historical=False,definition=None):
    v=version(summary)
    files=historical_files(body,v["source"],v["packageSha256"],definition) if historical else checked_files(body,v["source"],v["packageSha256"])
    require(digest(files[MANIFEST])==v["manifestSha256"])
    return files


def plan_id(value):
    return "b-"+digest(b"intelliman/native-health-bootstrap/v1\n"+canonical(value))


def make_plan(run,prior,candidate,prior_files,candidate_files,prior_definition):
    require(isinstance(run,str) and re.fullmatch(r"[1-9][0-9]{0,17}",run))
    prior,candidate=version(prior),version(candidate);require(prior["source"]!=candidate["source"])
    require(all(prior_files[name]==candidate_files[name] for name in UNITS))
    base={Path(name).name:digest(prior_files[name]) for name in UNITS}
    value={"schema":1,"environment":"TEST","run":run,"prior":prior,"candidate":candidate,
           "baseUnits":base,"dropinSha256":digest(dropin(candidate["source"])),
           "priorDefinitionSha256":digest(prior_definition)}
    return {**value,"bootstrapId":plan_id(value)}


def _write_once(path,data,uid,limit=MAX_FILE):
    require(isinstance(data,bytes) and 0<len(data)<=limit)
    if path.exists() or path.is_symlink():
        require(_owner_bytes(path,uid,limit)==data);return False
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as stream:
        os.fchmod(stream.fileno(),0o600);stream.write(data);stream.flush();os.fsync(stream.fileno())
    _fsync_dir(path.parent)
    require(_owner_bytes(path,uid,limit)==data)
    return True


def _new_dir(path,uid):
    if not path.exists() and not path.is_symlink():
        path.mkdir(mode=0o700);_fsync_dir(path.parent)
    private_dir(path,uid)


class BootstrapFiles:
    """Exact one-time bootstrap files; native/systemd admission is external.

    Active prior, base units, all retained archives and any foreign path are
    preserved. Only the already created exact bootstrap drop-in/enrollment
    may be retired by moving them into this bootstrap's private journal.
    Pointer reversal is legal only after exact candidate pointer readback.
    """
    EVENTS=("intent","staged","timer-stop-intent","timer-stopped","switch-intent","switched",
            "candidate-proof","enroll-intent","enrolled","reload-intent","reloaded","timer-start-intent",
            "timer-started","complete","restore-timer-stop-intent","restore-timer-stopped","restore-intent","restored-pointer","retired-enrollment",
            "restore-reload-intent","restore-reloaded","restore-timer-intent","restore-timer-started","restored")

    def __init__(self,root,units,run,prior,candidate,old,new,*,prior_definition=None,minimum_free=FLOOR):
        self.root,self.units=Path(root),Path(units);self.uid=os.getuid()
        require(self.uid>0 and type(minimum_free) is int and minimum_free>=0)
        self.old,self.new=old,new;self.minimum_free=minimum_free
        self.prior_files=checked_archive(old,prior,historical=True,definition=prior_definition)
        self.candidate_files=checked_archive(new,candidate)
        definition=self.prior_files.get(DEFINITION) if prior_definition is None else prior_definition
        self.plan=make_plan(run,prior,candidate,self.prior_files,self.candidate_files,definition)
        self.history=self.root/"guardian-bootstrap-history";self.journal=self.history/self.plan["bootstrapId"]
        private_dir(self.root,self.uid)
        require(self.units.is_absolute() and self.units.resolve(strict=True)==self.units)
        self.check_units()
        self.check_prior()

    def check_prior(self):
        read_staged(self.root/self.plan["prior"]["source"],self.prior_files,self.uid)

    def check_units(self):
        for unit in UNITS:
            data=_owner_bytes(self.units/Path(unit).name,self.uid,MAX_FILE)
            require(data==self.prior_files[unit]==self.candidate_files[unit])

    def current(self):
        source=_active(self.root,self.uid)
        for v in (self.plan["prior"],self.plan["candidate"]):
            if source==v["source"]:
                if v==self.plan["prior"]:self.check_prior()
                else:require(_version(self.root,(source,v["packageSha256"],self.new),self.uid)[0]==v)
                return v
        raise ValueError("Foreign bootstrap current source.")

    def get(self,event):
        require(event in self.EVENTS)
        for path in (self.history,self.journal):
            if not path.exists() and not path.is_symlink():return None
            private_dir(path,self.uid)
        path=self.journal/(event+".json")
        if not path.exists() and not path.is_symlink():return None
        raw=_owner_bytes(path,self.uid,MAX_FILE);value=json.loads(raw)
        require(isinstance(value,dict) and canonical(value)==raw)
        return value

    def record(self,event,value):
        require(event in self.EVENTS and isinstance(value,dict))
        _new_dir(self.history,self.uid);_new_dir(self.journal,self.uid)
        _write_once(self.journal/(event+".json"),canonical(value),self.uid)
        require(self.get(event)==value)

    def enrollment_bytes(self):
        v=self.plan["candidate"]
        return canonical({"schema":1,"environment":"TEST","initialVersion":v,"guardianVersion":v,
                          "baseUnits":self.plan["baseUnits"],"dropinSha256":self.plan["dropinSha256"]})

    def owned_enrollment(self):
        file=self.root/ENROLLMENT;d=self.units/(SERVICE+".d");i=self.units/DROPIN
        file_present=file.exists() or file.is_symlink()
        dropin_present=i.exists() or i.is_symlink()
        if file_present:require(_owner_bytes(file,self.uid,MAX_FILE)==self.enrollment_bytes())
        if d.exists() or d.is_symlink():
            private_dir(d,self.uid);require({p.name for p in d.iterdir()}<= {"guardian.conf"})
        if dropin_present:require(_owner_bytes(i,self.uid,MAX_FILE)==dropin(self.plan["candidate"]["source"]))
        return file_present,dropin_present

    def start_admission(self):
        require(self.get("intent") is None and self.current()==self.plan["prior"] and self.owned_enrollment()==(False,False)
                and not (self.units/(SERVICE+".d")).exists() and not (self.units/(SERVICE+".d")).is_symlink())
        # A previous bootstrap's staged guardian scope must never be reused
        # by a different plan without explicit verified reconciliation.
        require(not (self.root/"guardian").exists() and not (self.root/"guardian").is_symlink())
        self.check_units();self.check_prior()
        return self.plan

    def stage_both(self):
        require(self.get("intent")==self.plan and self.current()==self.plan["prior"]
                and self.owned_enrollment()==(False,False))
        v=self.plan["candidate"]
        stage(self.root,self.new,v["source"],v["packageSha256"],minimum_free=self.minimum_free)
        guardian=self.root/"guardian";_new_dir(guardian,self.uid)
        stage(guardian,self.new,v["source"],v["packageSha256"],minimum_free=self.minimum_free)
        _write_once(guardian/(v["source"]+".tar.gz"),self.new,self.uid,MAX_TOTAL)
        require(_version(guardian,(v["source"],v["packageSha256"],self.new),self.uid)[0]==v)
        require(self.current()==self.plan["prior"] and self.owned_enrollment()==(False,False))
        self.record("staged",v)

    def switch_pointer(self,*,restore=False):
        require(type(restore) is bool and self.get("intent")==self.plan and self.get("staged")==self.plan["candidate"])
        prior,candidate=self.plan["prior"],self.plan["candidate"]
        event="restore-intent" if restore else "switch-intent"
        before,after=(candidate,prior) if restore else (prior,candidate)
        require(self.get(event)=={"bootstrapId":self.plan["bootstrapId"],"before":before,"after":after}
                and self.current()==before)
        if restore:require(self.get("switched")==candidate)
        else:require(self.get("timer-stopped")=={"timer":"inactive","service":"inactive"})
        temp=self.root/(".bootstrap-"+self.plan["bootstrapId"]+("-restore" if restore else "-switch"))
        require(not temp.exists() and not temp.is_symlink())
        temp.symlink_to(self.root/after["source"],target_is_directory=True)
        require(self.current()==before)
        os.replace(temp,self.root/"current");_fsync_dir(self.root)
        require(self.current()==after)

    def create_enrollment(self):
        v=self.plan["candidate"]
        require(self.get("intent")==self.plan and self.get("enroll-intent")==v and self.current()==v
                and self.get("candidate-proof")=={"version":v,"status":"passed"})
        _write_once(self.root/ENROLLMENT,self.enrollment_bytes(),self.uid)
        d=self.units/(SERVICE+".d");_new_dir(d,self.uid)
        _write_once(self.units/DROPIN,dropin(v["source"]),self.uid)
        enrolled,_=checked_enrollment(self.root,self.units,self.root/"guardian"/v["source"])
        require(enrolled["initialVersion"]==v and self.owned_enrollment()==(True,True))

    def retire_own_enrollment(self):
        v=self.plan["candidate"]
        require(self.get("intent")==self.plan and self.get("enroll-intent")==v
                and self.get("restore-intent") is not None and self.current()==self.plan["prior"])
        present,drop=self.owned_enrollment()
        for action,path,name,data in ((present,self.root/ENROLLMENT,"retired-enrollment.bytes.json",self.enrollment_bytes()),
                                      (drop,self.units/DROPIN,"retired-guardian.conf",dropin(v["source"]))):
            if action:
                target=self.journal/name;require(not target.exists() and not target.is_symlink())
                require(_owner_bytes(path,self.uid,MAX_FILE)==data)
                os.rename(path,target);_fsync_dir(path.parent);_fsync_dir(self.journal)
                require(_owner_bytes(target,self.uid,MAX_FILE)==data)
        d=self.units/(SERVICE+".d")
        if d.exists() or d.is_symlink():
            private_dir(d,self.uid);require(not list(d.iterdir()))
            d.rmdir();_fsync_dir(d.parent)
        require(self.owned_enrollment()==(False,False))


def standby(port,*,timer=None,effective=None,service_inactive=True,allow_failed_stopped=False):
    from edge_control import checked_health
    h=checked_health(port.health(),"TEST")
    require(h["allOwnedPodsStopped"] and h["additionalPodCount"]==0 and h["graphFreeBytes"]>=FLOOR
            and port.owner_verified() is True)
    s=port.system()
    require(isinstance(s,dict) and set(s)=={"timer","service","effective"} and s["timer"] in ("active","inactive")
            and s["service"] in ("active","inactive","activating","failed","failed-stopped")
            and s["effective"] in ("base","guardian"))
    if timer is not None:require(s["timer"]==timer)
    if service_inactive:require(s["service"]=="inactive" or allow_failed_stopped and s["service"]=="failed-stopped")
    if effective is not None:require(s["effective"]==effective)
    return s


def marker(files,ch,expected,call,read):
    # Intent-before-mutation. A lost action response is only read back
    # once, never accepted as permission to repeat a native action.
    require(files.get(ch) is None)
    files.record(ch,expected)
    try:call()
    except (OSError,RuntimeError):pass
    return read()


def bootstrap_inspect(files,port):
    current=files.current();file,drop=files.owned_enrollment();system=port.system()
    files.check_units()
    return {"bootstrapId":files.plan["bootstrapId"],"current":current,
            "timer":system["timer"],"service":system["service"],"effective":system["effective"],
            "enrollmentPresent":file,"dropinPresent":drop,
            "complete":files.get("complete") is not None and files.get("restored") is None,"restored":files.get("restored") is not None,
            "nativeRelayActivated":False,"providerContact":False}


def bootstrap_restore(files,port):
    """Exact, separately admitted restoration if local candidate fails.

    A deliberate restoration never repeats the original bootstrap or an
    unknown queued mutation. Its own durable intent and stopped service
    proof precede each exact reverse change; it preserves all archives.
    """
    plan=files.plan;prior,candidate=plan["prior"],plan["candidate"]
    require(files.get("intent")==plan and files.get("staged")==candidate and files.get("switched")==candidate
            and files.get("restore-intent") is None and files.current()==candidate)
    # The existing owned health service must be inactive, and timer already
    # stopped by the original attempt. If it has started, a separate exact
    # stop admission is required rather than stopping an unknown service.
    before=standby(port,timer="inactive",allow_failed_stopped=True)
    require(port.proofs_stopped() is True)
    reverse={"bootstrapId":plan["bootstrapId"],"before":candidate,"after":prior}
    current=marker(files,"restore-intent",reverse,lambda:files.switch_pointer(restore=True),files.current)
    require(current==prior)
    files.record("restored-pointer",prior)
    if files.get("enroll-intent") is not None:
        files.retire_own_enrollment()
        files.record("retired-enrollment",{"candidate":candidate,"retained":True})
        actual=marker(files,"restore-reload-intent",{"effective":"base"},port.reload,port.system)
        require(actual["effective"]=="base" and actual["timer"]=="inactive" and actual["service"] in ("inactive","failed-stopped"))
        files.record("restore-reloaded",{"effective":"base"})
    else:require(before["effective"]=="base" and files.owned_enrollment()==(False,False))
    standby(port,timer="inactive",effective="base",allow_failed_stopped=True)
    actual=marker(files,"restore-timer-intent",{"timer":"active"},port.start_timer,port.system)
    require(actual["timer"]=="active" and actual["effective"]=="base" and files.current()==prior)
    files.record("restore-timer-started",{"timer":"active"})
    result={**bootstrap_inspect(files,port),"restored":True,"complete":False}
    require(result["current"]==prior and not result["enrollmentPresent"] and not result["dropinPresent"])
    files.record("restored",result)
    return result


def bootstrap_install(files,port):
    """One exact bootstrap attempt; never called by a normal remote request."""
    plan=files.start_admission();prior,candidate=plan["prior"],plan["candidate"]
    standby(port,timer="active",effective="base")
    files.record("intent",plan)
    # Inactive source copies are prepared while original timer still owns
    # current. A failed stage leaves the original live health timer intact.
    files.stage_both()
    standby(port,timer="active",effective="base")
    state=marker(files,"timer-stop-intent",{"timer":"inactive"},port.stop_timer,port.await_quiet)
    require(state=={"timer":"inactive","service":"inactive","effective":"base"})
    files.record("timer-stopped",{"timer":"inactive","service":"inactive"})
    standby(port,timer="inactive",effective="base")
    reverse={"bootstrapId":plan["bootstrapId"],"before":prior,"after":candidate}
    current=marker(files,"switch-intent",reverse,files.switch_pointer,files.current)
    require(current==candidate)
    files.record("switched",candidate)
    standby(port,timer="inactive",effective="base")
    proof=port.prove(candidate,plan["bootstrapId"])
    require(isinstance(proof,dict) and set(proof)=={"version","status","processExited"}
            and proof["version"]==candidate and proof["status"] in ("passed","failed","unconfirmed")
            and type(proof["processExited"]) is bool
            and (proof["status"]=="unconfirmed" or proof["processExited"]))
    if proof["status"]=="unconfirmed":
        # Never infer a failed/finished process from an unavailable proof.
        return bootstrap_inspect(files,port)
    files.record("candidate-proof",{"version":candidate,"status":proof["status"]})
    if proof["status"]=="failed":return bootstrap_restore(files,port)
    try:
        status=marker(files,"enroll-intent",candidate,files.create_enrollment,files.owned_enrollment)
        if status!=(True,True):
            return bootstrap_restore(files,port)
        files.record("enrolled",candidate)
        standby(port,timer="inactive",effective="base")
        actual=marker(files,"reload-intent",{"effective":"guardian"},port.reload,port.system)
        if actual["effective"]!="guardian":
            return bootstrap_restore(files,port)
        require(actual["timer"]=="inactive" and actual["service"]=="inactive")
        files.record("reloaded",{"effective":"guardian"})
        standby(port,timer="inactive",effective="guardian")
        actual=marker(files,"timer-start-intent",{"timer":"active"},port.start_timer,port.system)
        if actual["timer"]!="active":
            return bootstrap_restore(files,port)
        require(actual["effective"]=="guardian" and files.current()==candidate)
        files.record("timer-started",{"timer":"active"})
    except (OSError,RuntimeError):
        # Exact inspection may establish that all owned service work has
        # ceased; only then can the explicitly admitted restore routine run.
        # ValueError/foreign bytes never authorize cleanup.
        return bootstrap_inspect(files,port)
    result={**bootstrap_inspect(files,port),"complete":True,"restored":False}
    require(result["current"]==candidate and result["enrollmentPresent"] and result["dropinPresent"])
    files.record("complete",result)
    return result


def bootstrap_stop_for_restore(files,port):
    """One separately selected restoration of a locally completed bootstrap.

    It is not an automatic second attempt; prove exact installed guardian
    and current candidate first, then stop only the dedicated health timer
    and await its already running health service if necessary.
    """
    candidate=files.plan["candidate"]
    require(files.get("intent")==files.plan and files.get("complete") is not None
            and files.get("restore-intent") is None and files.current()==candidate
            and files.owned_enrollment()==(True,True))
    standby(port,timer="active",effective="guardian",service_inactive=False)
    actual=marker(files,"restore-timer-stop-intent",{"timer":"inactive"},port.stop_timer,port.await_quiet)
    require(actual["timer"]=="inactive" and actual["service"] in ("inactive","failed-stopped") and actual["effective"]=="guardian")
    files.record("restore-timer-stopped",{"timer":"inactive","service":actual["service"]})
    return bootstrap_restore(files,port)
