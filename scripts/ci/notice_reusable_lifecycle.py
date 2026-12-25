"""Pure lifecycle admission for two ephemeral resources on fixed TEST foundation."""
from dataclasses import dataclass
from datetime import timedelta
import re

from notice_fixture_preview import NUMBER
from notice_fixture_lifecycle import (ACTIVE, TERMINAL, bounded_stamp, identifier,
    normalized_guid, exact_record, created_record, check_creation_record, start_attempt,
    checked_table, checked_baseline, utc_stamp)
from notice_reusable_model import ACCOUNT, IDENTITY, PIN, SDK, PURPOSE, SCENARIO, SHA, digest, startup
from notice_fixture_foundation import paths


def require(ok):
    if not ok: raise ValueError("Reusable fixture ownership unconfirmed.")


ORDER=("job","table")


@dataclass(frozen=True)
class Spec:
    scope: str
    run: str
    source: str
    arm_sha256: str

    def __post_init__(self):
        paths(self.scope)
        require(NUMBER.fullmatch(self.run) and SHA.fullmatch(self.source)
                and re.fullmatch("[a-f0-9]{64}",self.arm_sha256))

    @property
    def trial(self): return digest(('intelliman/hosted-notice-reusable/v1\n'+self.run+'\n'+self.source).encode('ascii'))[:16]

    @property
    def name(self): return "im124r-"+self.trial

    @property
    def ids(self):
        return {"job":self.scope+"Microsoft.App/jobs/"+self.name,
                "table":self.scope+"Microsoft.Storage/storageAccounts/"+ACCOUNT+"/tableServices/default/tables/im124h"+self.trial}

    @property
    def identity(self): return paths(self.scope)["identity"]

    @property
    def environment(self): return self.scope+"Microsoft.App/managedEnvironments/intelliman-aca-test"

    @property
    def tags(self): return {"purpose":PURPOSE,"trial":self.trial}


def preview_shape(value,spec):
    require(value.get("status")=="Succeeded" and not value.get("error"))
    expected={x.lower() for x in spec.ids.values()}
    seen=set();created=set()
    require(isinstance(value.get("changes"),list) and len(value["changes"])<=10000)
    for row in value["changes"]:
        rid=row["resourceId"].lower();kind=row["changeType"]
        require(rid.startswith(spec.scope.lower()) and rid not in seen)
        seen.add(rid)
        if kind=="Create":
            require(rid in expected);created.add(rid)
        else:require(kind in ("Ignore","NoChange") and rid not in expected)
    require(created==expected)


def checked_template(template,spec,identity):
    require(not template.get("initContainers") and not template.get("volumes")
            and isinstance(template.get("containers"),list) and len(template["containers"])==1)
    c=template["containers"][0]
    require(c["name"]=="proof" and c["image"]==SDK and c["command"]==["/bin/bash","-c"]
            and c["args"]==[startup(),"im124r-fixture",PIN,ACCOUNT,spec.trial,identity["client"]]
            and not c.get("env") and not c.get("volumeMounts") and not c.get("probes"))
    resources=c["resources"]
    require(type(resources["cpu"]) in (int,float) and resources["cpu"]==1.0 and resources["memory"]=="2Gi")


def checked_job(row,spec,identity):
    identifier(row["id"],spec.ids["job"])
    require(row["location"].lower().replace(" ","")=="westus2" and row["tags"]==spec.tags)
    assigned=row["identity"];owners=assigned["userAssignedIdentities"]
    require(assigned["type"]=="UserAssigned" and isinstance(owners,dict) and len(owners)==1)
    owner,=owners
    identifier(owner,spec.identity)
    identifier(owners[owner]["principalId"],identity["principal"])
    identifier(owners[owner]["clientId"],identity["client"])
    props=row["properties"];configuration=props["configuration"]
    identifier(props["environmentId"],spec.environment)
    require(props["provisioningState"]=="Succeeded" and props["workloadProfileName"]=="Consumption"
            and configuration["triggerType"]=="Manual" and configuration["replicaTimeout"]==600
            and configuration["replicaRetryLimit"]==0
            and configuration["manualTriggerConfig"]=={"parallelism":1,"replicaCompletionCount":1}
            and not configuration.get("secrets") and not configuration.get("registries")
            and not configuration.get("scheduleTriggerConfig") and not configuration.get("eventTriggerConfig")
            and isinstance(configuration["identitySettings"],list) and len(configuration["identitySettings"])==1)
    setting=configuration["identitySettings"][0]
    identifier(setting["identity"],spec.identity);require(setting["lifecycle"]=="Main")
    checked_template(props["template"],spec,identity)


def remaining(resources,spec,identity):
    require(set(resources)==set(ORDER))
    names=[name for name in ORDER if resources[name] is not None]
    require(names==list(ORDER[len(ORDER)-len(names):]))
    if "job" in names: checked_job(resources["job"],spec,identity)
    if "table" in names: checked_table(resources["table"],spec)
    return names


def execution(row,spec,identity,attempted):
    require(isinstance(row,dict) and isinstance(row.get("name"),str)
            and re.fullmatch("[A-Za-z0-9._()-]{1,128}",row["name"]) and row["name"].startswith(spec.name+"-"))
    if row.get("id") is not None: identifier(row["id"],spec.ids["job"]+"/executions/"+row["name"])
    props=row["properties"];state=props["status"]
    require(state in ACTIVE|TERMINAL)
    checked_template(props["template"],spec,identity)
    started=bounded_stamp(props["startTime"])
    require(attempted.utcoffset()==timedelta(0) and started>=attempted-timedelta(seconds=30))
    if state not in TERMINAL:return {"name":row["name"],"state":state,"started":started,"ended":None}
    ended=bounded_stamp(props["endTime"])
    require(started<=ended and (ended-started).total_seconds()<=660)
    return {"name":row["name"],"state":state,"started":started,"ended":ended}


def terminal(listed,point,spec,identity,attempted):
    require(isinstance(listed,list) and len(listed)==1)
    a=execution(listed[0],spec,identity,attempted);b=execution(point,spec,identity,attempted)
    require(a==b and a["state"] in TERMINAL)
    elapsed=(a["ended"]-a["started"]).total_seconds()
    return {"execution":a["name"],"state":a["state"],"elapsedSeconds":elapsed,
            "exactTemplate":True,"oneExecution":True,
            "physicalAssertionsPassed":a["state"]=="Succeeded" and 60<=elapsed<=660,
            "providerCall":False}


def plan_record(spec,baseline,identity):
    require(set(identity)=={"client","principal"} and all(normalized_guid(v)==v for v in identity.values()))
    return {"schema":1,"scenario":SCENARIO,"environment":"TEST","source":spec.source,"run":spec.run,
            "nonce":spec.trial,"compiledArmSha256":spec.arm_sha256,"startupSha256":digest(startup().encode()),
            "ids":spec.ids,"baselineSha256":checked_baseline(baseline),"foundationIdentity":identity,"providerCall":False}


def foundation_matches(port,identity):
    require(port.foundation()==identity)


def terminal_record(journal,plan,port,spec,identity,*,persist):
    attempted=start_attempt(journal,plan)
    if attempted is None:
        require(journal.get("terminal") is None and port.executions()==[])
        return None
    existing=journal.get("terminal")
    if existing is not None:
        require(set(existing)=={"schema","run","source","result"} and existing["schema"]==1
                and existing["run"]==plan["run"] and existing["source"]==plan["source"])
        result=existing["result"]
        require(set(result)=={"execution","state","elapsedSeconds","exactTemplate","oneExecution",
                             "physicalAssertionsPassed","providerCall"} and result["state"] in TERMINAL
                and type(result["elapsedSeconds"]) in (float,int) and 0<=result["elapsedSeconds"]<=660
                and re.fullmatch("[A-Za-z0-9._()-]{1,128}",result["execution"])
                and result["execution"].startswith(spec.name+"-")
                and result["exactTemplate"] is True and result["oneExecution"] is True
                and result["providerCall"] is False
                and result["physicalAssertionsPassed"] is (result["state"]=="Succeeded" and result["elapsedSeconds"]>=60))
        if port.resources()["job"] is not None:
            listed=port.executions()
            require(len(listed)==1 and listed[0]["name"]==result["execution"])
            require(terminal(listed,port.execution(result["execution"]),spec,identity,attempted)==result)
        return result
    listed,point=port.await_terminal(attempted,identity)
    result=terminal(listed,point,spec,identity,attempted)
    if persist: exact_record(journal,"terminal",{"schema":1,"run":plan["run"],"source":plan["source"],"result":result})
    return result


def cleanup(journal,plan,port,spec,identity,*,apply):
    foundation_matches(port,identity)
    result=terminal_record(journal,plan,port,spec,identity,persist=apply)
    names=remaining(port.resources(),spec,identity)
    for name in ORDER:
        if not apply or name not in names:continue
        foundation_matches(port,identity)
        current=remaining(port.resources(),spec,identity)
        require(current and current[0]==name and journal.get("delete-"+name) is None)
        marker={"schema":1,"run":plan["run"],"source":plan["source"],"resource":name,"id":spec.ids[name]}
        exact_record(journal,"delete-"+name,marker)
        try:port.delete_once(name,identity)
        except (OSError,RuntimeError):pass
        port.await_absent(name)
        require(port.resources()[name] is None)
    foundation_matches(port,identity)
    left=remaining(port.resources(),spec,identity)
    if apply:require(not left)
    stable=port.baseline_digest()==plan["baselineSha256"]
    public={"scenario":SCENARIO,"run":plan["run"],"source":plan["source"],
            "compiledArmSha256":plan["compiledArmSha256"],"createdTwoVerified":True,
            "terminal":result["state"] if result else None,"elapsedSeconds":result["elapsedSeconds"] if result else None,
            "oneExecution":result is not None,"physicalAssertionsPassed":bool(result and result["physicalAssertionsPassed"]),
            "remainingResources":len(left),"finalAbsent":not left,"baselineUnchanged":stable,
            "foundationGrantUnchanged":True,"providerCall":False,"runtimeActivated":False}
    if apply and public["finalAbsent"] and stable:exact_record(journal,"cleanup",public)
    return public


def run_fixture(journal,port,spec,now,*,expected_foundation=None,interrupt_after_readback=False):
    require(type(interrupt_after_readback) is bool and journal.get("plan") is None)
    identity=port.foundation()
    if expected_foundation is not None:require(identity==expected_foundation)
    initial=port.resources()
    require(set(initial)==set(ORDER) and all(v is None for v in initial.values()) and port.deployment_absent())
    baseline=checked_baseline(port.baseline_digest())
    plan=plan_record(spec,baseline,identity);exact_record(journal,"plan",plan)
    result=None
    try:
        foundation_matches(port,identity)
        try:port.deploy_once(identity)
        except (OSError,RuntimeError):pass
        port.await_exact_deployment(spec.ids)
        foundation_matches(port,identity)
        require(remaining(port.resources(),spec,identity)==list(ORDER))
        exact_record(journal,"created",created_record(plan,identity))
        require(port.baseline_digest()==baseline and port.executions()==[])
        if not interrupt_after_readback:
            foundation_matches(port,identity)
            require(remaining(port.resources(),spec,identity)==list(ORDER)
                    and journal.get("start-intent") is None and port.executions()==[])
            exact_record(journal,"start-intent",{"schema":1,"run":spec.run,"source":spec.source,"attemptedUtc":utc_stamp(now())})
            try:port.start_once(identity)
            except (OSError,RuntimeError):pass
    finally:
        if journal.get("created") is not None:
            require(check_creation_record(journal,plan)==identity)
            result=cleanup(journal,plan,port,spec,identity,apply=True)
    require(result is not None and result["finalAbsent"] and result["baselineUnchanged"])
    require((interrupt_after_readback and not result["oneExecution"]) or (not interrupt_after_readback and result["physicalAssertionsPassed"]))
    return {**result,"plannedInterruptionAfterReadback":interrupt_after_readback}


def reconcile(journal,port,spec,*,apply):
    plan=journal.get("plan")
    require(isinstance(plan,dict))
    identity=port.foundation()
    require(plan==plan_record(spec,plan["baselineSha256"],identity))
    if journal.get("created") is None:
        initial=port.resources();require(set(initial)==set(ORDER))
        if all(v is None for v in initial.values()) and port.deployment_absent():
            require(journal.get("start-intent") is None and journal.get("terminal") is None)
            return {"scenario":SCENARIO,"createdTwoVerified":False,"oneExecution":False,
                    "physicalAssertionsPassed":False,"remainingResources":0,"finalAbsent":True,
                    "baselineUnchanged":port.baseline_digest()==plan["baselineSha256"],
                    "foundationGrantUnchanged":True,"providerCall":False,"runtimeActivated":False}
        require(journal.get("start-intent") is None and journal.get("terminal") is None)
        port.await_exact_deployment(spec.ids)
        foundation_matches(port,identity);require(remaining(port.resources(),spec,identity)==list(ORDER))
        if apply:exact_record(journal,"created",created_record(plan,identity))
    else:require(check_creation_record(journal,plan)==identity)
    return cleanup(journal,plan,port,spec,identity,apply=apply)
