"""Exact no-provider native notice fixture lifecycle admission (#178).

This module is deliberately pure. ARM resource/point evidence is supplied by
the protected TEST controller; no Azure call or resource mutation is exposed
here. A later adapter must verify these contracts before any one-time action.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import re

from notice_fixture_preview import GUID, PIN, SHA, checked_preview, nonce, scope_paths
from prepared_routing import require
from edge_control import utc_stamp, stamp

PURPOSE="im124h-hosted-session-notice-fixture"
SDK="mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17"
TABLE_ROLE="0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3"
TERMINAL=frozenset(("Succeeded","Failed","Stopped","Degraded"))
ACTIVE=frozenset(("Running","Processing","Unknown"))
ORDER=("job","assignment","table","identity")


def normalized_guid(value):
    require(isinstance(value,str) and re.fullmatch(GUID,value.lower()) and value.lower()!="00000000-0000-0000-0000-000000000000")
    return value.lower()


def identifier(value,expected):
    require(isinstance(value,str) and value.lower()==expected.lower())


def bounded_stamp(value):
    require(isinstance(value,str) and len(value)<=40 and re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|\+00:00)",value))
    result=datetime.fromisoformat(value.replace("Z","+00:00"))
    require(result.utcoffset()==timedelta(0))
    return result


@dataclass(frozen=True)
class Spec:
    scope:str
    run:str
    source:str
    arm_sha256:str
    startup:str
    assignment:str

    def __post_init__(self):
        require(re.fullmatch(r"[a-f0-9]{64}",self.arm_sha256) and isinstance(self.startup,str)
                and 0<len(self.startup.encode())<=16*1024)
        _,prefix=scope_paths(self.scope,self.trial)
        require(isinstance(self.assignment,str) and self.assignment.lower().startswith(prefix)
                and re.fullmatch(GUID,self.assignment.lower()[len(prefix):]))

    @property
    def trial(self):return nonce(self.run,self.source)

    @property
    def name(self):return "im124h-"+self.trial

    @property
    def ids(self):
        return {"job":self.scope+"Microsoft.App/jobs/"+self.name,
                "assignment":self.assignment,
                "table":self.scope+"Microsoft.Storage/storageAccounts/intellimanstdtest/tableServices/default/tables/im124h"+self.trial,
                "identity":self.scope+"Microsoft.ManagedIdentity/userAssignedIdentities/"+self.name+"-mi"}

    @property
    def tags(self):return {"purpose":PURPOSE,"trial":self.trial}

    @property
    def role(self):return "/subscriptions/"+self.scope.split("/")[2]+"/providers/Microsoft.Authorization/roleDefinitions/"+TABLE_ROLE

    @property
    def environment(self):return self.scope+"Microsoft.App/managedEnvironments/intelliman-aca-test"


def admission(scope,run,source,arm_sha256,startup,whatif):
    trial=nonce(run,source)
    checked_preview(whatif,scope,trial)
    _,prefix=scope_paths(scope,trial)
    grants=[c["resourceId"] for c in whatif["changes"]
            if c["changeType"]=="Create" and c["resourceId"].lower().startswith(prefix)]
    require(len(grants)==1)
    return Spec(scope,run,source,arm_sha256,startup,grants[0])


def tagged(item,spec,name):
    identifier(item["id"],spec.ids[name])
    require(item["location"].lower().replace(" ","")=="westus2"
            and item["tags"]==spec.tags)


def checked_identity(item,spec,tenant):
    tagged(item,spec,"identity")
    props=item["properties"]
    require(props.get("provisioningState") in (None,"Succeeded"))
    identifier(props["tenantId"],normalized_guid(tenant))
    return {"principal":normalized_guid(props["principalId"]),"client":normalized_guid(props["clientId"])}


def checked_grant(item,spec,identity):
    identifier(item["id"],spec.ids["assignment"])
    props=item["properties"]
    identifier(props["scope"],spec.ids["table"])
    identifier(props["roleDefinitionId"],spec.role)
    identifier(props["principalId"],identity["principal"])
    require(props["principalType"]=="ServicePrincipal" and not props.get("condition")
            and not props.get("delegatedManagedIdentityResourceId"))


def checked_role_inventory(rows,spec,identity,*,absent=False):
    require(isinstance(rows,list) and len(rows)==(0 if absent else 1))
    if not absent:
        row=rows[0]
        identifier(row["id"],spec.ids["assignment"])
        identifier(row["scope"],spec.ids["table"])
        identifier(row["roleDefinitionId"],spec.role)
        identifier(row["principalId"],identity["principal"])
        require(not row.get("condition") and not row.get("delegatedManagedIdentityResourceId"))


def checked_table(item,spec):
    identifier(item["id"],spec.ids["table"])
    require(item.get("type","").lower()=="microsoft.storage/storageaccounts/tableservices/tables"
            and item.get("properties",{}).get("provisioningState") in (None,"Succeeded"))


def checked_template(template,spec,identity):
    require(not template.get("initContainers") and not template.get("volumes")
            and isinstance(template.get("containers"),list) and len(template["containers"])==1)
    container=template["containers"][0]
    require(container["name"]=="proof" and container["image"]==SDK
            and container["command"]==["/bin/bash","-c"]
            and container["args"]==[spec.startup,"im124h-fixture",PIN,"intellimanstdtest",spec.trial,identity["client"]]
            and not container.get("env") and not container.get("volumeMounts") and not container.get("probes"))
    resources=container["resources"]
    require(type(resources["cpu"]) in (int,float) and resources["cpu"]==1.0 and resources["memory"]=="2Gi")


def checked_job(item,spec,identity):
    tagged(item,spec,"job")
    assignment=item["identity"];owners=assignment["userAssignedIdentities"]
    require(assignment["type"]=="UserAssigned" and isinstance(owners,dict) and len(owners)==1)
    owner,=owners.keys();identifier(owner,spec.ids["identity"])
    identifier(owners[owner]["principalId"],identity["principal"])
    identifier(owners[owner]["clientId"],identity["client"])
    props=item["properties"];configuration=props["configuration"]
    identifier(props["environmentId"],spec.environment)
    require(props["provisioningState"]=="Succeeded" and props["workloadProfileName"]=="Consumption"
            and configuration["triggerType"]=="Manual" and configuration["replicaTimeout"]==600
            and configuration["replicaRetryLimit"]==0
            and configuration["manualTriggerConfig"]=={"parallelism":1,"replicaCompletionCount":1}
            and not configuration.get("secrets") and not configuration.get("registries")
            and not configuration.get("scheduleTriggerConfig") and not configuration.get("eventTriggerConfig")
            and isinstance(configuration["identitySettings"],list) and len(configuration["identitySettings"])==1)
    item=configuration["identitySettings"][0]
    identifier(item["identity"],spec.ids["identity"]);require(item["lifecycle"]=="Main")
    checked_template(props["template"],spec,identity)


def checked_created(resources,spec,tenant,role_inventory):
    require(set(resources)==set(ORDER) and all(isinstance(resources[name],dict) for name in ORDER))
    checked_table(resources["table"],spec)
    identity=checked_identity(resources["identity"],spec,tenant)
    checked_grant(resources["assignment"],spec,identity)
    checked_job(resources["job"],spec,identity)
    checked_role_inventory(role_inventory,spec,identity)
    return identity


def checked_execution(row,spec,identity,attempted_at):
    # ARM 2025-07-01 list/point examples can omit the redundant id/type.
    # The controller must use the exact selected job/name path for both reads.
    require(isinstance(row,dict) and isinstance(row.get("name"),str)
            and re.fullmatch(r"[A-Za-z0-9._()-]{1,128}",row["name"])
            and row["name"].startswith(spec.name+"-"))
    if row.get("id") is not None:identifier(row["id"],spec.ids["job"]+"/executions/"+row["name"])
    props=row["properties"];status=props["status"]
    require(status in TERMINAL|ACTIVE)
    checked_template(props["template"],spec,identity)
    started=bounded_stamp(props["startTime"])
    require(attempted_at.utcoffset()==timedelta(0) and started>=attempted_at-timedelta(seconds=30))
    if status not in TERMINAL:
        return {"name":row["name"],"state":status,"started":started,"ended":None}
    ended=bounded_stamp(props["endTime"])
    require(started<=ended and (ended-started).total_seconds()<=660)
    return {"name":row["name"],"state":status,"started":started,"ended":ended}


def checked_terminal(listed,point,spec,identity,attempted_at):
    require(isinstance(listed,list) and len(listed)==1)
    first=checked_execution(listed[0],spec,identity,attempted_at)
    second=checked_execution(point,spec,identity,attempted_at)
    require(first==second and first["state"] in TERMINAL)
    elapsed=(first["ended"]-first["started"]).total_seconds()
    # Exact immutable shell uses set -e and only exits success after real
    # Table SDK and independent physical three-row assertions; a fast green
    # job cannot have exercised the required real minute.
    success=first["state"]=="Succeeded" and 60<=elapsed<=660
    return {"execution":first["name"],"state":first["state"],"elapsedSeconds":elapsed,
            "exactTemplate":True,"oneExecution":True,"physicalAssertionsPassed":success,
            "providerCall":False}


def checked_remaining(resources,spec,tenant,identity,role_inventory):
    """Verify any surviving resources after an exact complete creation receipt.

    Cleanup order prevents deleting the identity/table while a job or broader
    grant can still exist. Missing/foreign/unverified creation data is never
    transformed into an authorization by this helper.
    """
    require(set(resources)==set(ORDER))
    # Only an already verified sequence of absent prefixes is allowed after
    # part of the cleanup. Foreign disappearance of a later dependency while
    # a predecessor survives is unconfirmed, not an opportunity to delete.
    present=[name for name in ORDER if resources[name] is not None]
    require(present==list(ORDER[len(ORDER)-len(present):]))
    if resources["identity"] is not None:
        require(checked_identity(resources["identity"],spec,tenant)==identity)
    if resources["table"] is not None:checked_table(resources["table"],spec)
    if resources["assignment"] is not None:checked_grant(resources["assignment"],spec,identity)
    if resources["job"] is not None:checked_job(resources["job"],spec,identity)
    checked_role_inventory(role_inventory,spec,identity,absent=resources["assignment"] is None)
    return present


class PlannedInterruption(Exception):
    """Fixed fixture abort, never a real relay or production stop."""


def checked_baseline(value):
    require(isinstance(value,str) and re.fullmatch(r"[a-f0-9]{64}",value))
    return value


def exact_plan(spec,baseline):
    return {"schema":1,"scenario":"notice-hosted","environment":"TEST","source":spec.source,
            "run":spec.run,"nonce":spec.trial,"compiledArmSha256":spec.arm_sha256,
            "startupSha256":hashlib.sha256(spec.startup.encode()).hexdigest(),
            "ids":spec.ids,"baselineSha256":checked_baseline(baseline),"providerCall":False}


def exact_record(journal,key,expected):
    """A private append-only event; a failed response is only read back.

    The journal adapter must use a single conditional create and independently
    read bytes. It exposes no update or deletion operation.
    """
    current=journal.get(key)
    if current is None:
        try:journal.create(key,expected)
        except (OSError,RuntimeError):pass
        current=journal.get(key)
    require(current==expected)
    return current


def created_record(plan,identity):
    return {"schema":1,"source":plan["source"],"run":plan["run"],
            "compiledArmSha256":plan["compiledArmSha256"],"identity":identity}


def check_creation_record(journal,plan):
    created=journal.get("created")
    require(isinstance(created,dict) and set(created)=={"schema","source","run","compiledArmSha256","identity"})
    identity=created["identity"]
    require(set(identity)=={"client","principal"} and all(normalized_guid(v)==v for v in identity.values())
            and created==created_record(plan,identity))
    return identity


def start_attempt(journal,plan):
    value=journal.get("start-intent")
    if value is None:return None
    require(isinstance(value,dict) and set(value)=={"schema","run","source","attemptedUtc"}
            and value["schema"]==1 and value["run"]==plan["run"] and value["source"]==plan["source"])
    return stamp(value["attemptedUtc"])


def terminal_record(journal,plan,port,spec,identity,*,persist):
    attempted=start_attempt(journal,plan)
    if attempted is None:
        require(journal.get("terminal") is None and port.executions()==[])
        return None
    existing=journal.get("terminal")
    if existing is not None:
        require(isinstance(existing,dict) and set(existing)=={"schema","run","source","result"}
                and existing["schema"]==1 and existing["run"]==plan["run"] and existing["source"]==plan["source"])
        result=existing["result"]
        require(isinstance(result,dict) and set(result)=={"execution","state","elapsedSeconds","exactTemplate",
                "oneExecution","physicalAssertionsPassed","providerCall"} and result["state"] in TERMINAL
                and type(result["elapsedSeconds"]) in (int,float) and 0<=result["elapsedSeconds"]<=660
                and isinstance(result["execution"],str) and re.fullmatch(r"[A-Za-z0-9._()-]{1,128}",result["execution"])
                and result["execution"].startswith(spec.name+"-")
                and result["exactTemplate"] is True and result["oneExecution"] is True and result["providerCall"] is False
                and result["physicalAssertionsPassed"] is (result["state"]=="Succeeded" and result["elapsedSeconds"]>=60))
        # If the job still exists, independent point/list terminal readback
        # must continue agreeing with its recorded observation.
        if port.resources()["job"] is not None:
            listed=port.executions()
            require(len(listed)==1 and listed[0]["name"]==result["execution"])
            actual=checked_terminal(listed,port.execution(result["execution"]),spec,identity,attempted)
            require(actual==result)
        return result
    # No terminal record: await at most the registered bounded job time.
    # The port may never re-submit or stop an uncertain execution.
    listed,point=port.await_terminal(attempted)
    result=checked_terminal(listed,point,spec,identity,attempted)
    if persist:
        exact_record(journal,"terminal",{"schema":1,"run":plan["run"],"source":plan["source"],"result":result})
    return result


def cleanup(journal,plan,port,spec,tenant,identity,*,apply):
    require(type(apply) is bool)
    # Retain actual terminal evidence before touching the job. If the start
    # response is unknown/unconfirmed, no deletion of a potentially active job.
    terminal=terminal_record(journal,plan,port,spec,identity,persist=apply)
    resources=port.resources()
    present=checked_remaining(resources,spec,tenant,identity,port.roles(identity["principal"]))
    for name in ORDER:
        if not apply or name not in present:continue
        # Each fresh read proves the complete remaining owned suffix again.
        current=port.resources()
        remaining=checked_remaining(current,spec,tenant,identity,port.roles(identity["principal"]))
        require(remaining and remaining[0]==name)
        marker={"schema":1,"run":plan["run"],"source":plan["source"],"resource":name,"id":spec.ids[name]}
        # A recorded but unconfirmed deletion is not retried by any later
        # reconciliation automatically. Readback may establish absence.
        require(journal.get("delete-"+name) is None)
        exact_record(journal,"delete-"+name,marker)
        try:port.delete_once(name)
        except (OSError,RuntimeError):pass
        port.await_absent(name)
        require(port.resources()[name] is None)
    remaining=checked_remaining(port.resources(),spec,tenant,identity,port.roles(identity["principal"]))
    if apply:require(not remaining)
    stable=port.baseline_digest()==plan["baselineSha256"]
    result={"scenario":"notice-hosted","run":plan["run"],"source":plan["source"],
            "compiledArmSha256":plan["compiledArmSha256"],"createdFourVerified":True,
            "terminal":terminal["state"] if terminal else None,
            "elapsedSeconds":terminal["elapsedSeconds"] if terminal else None,
            "oneExecution":terminal is not None,
            "physicalAssertionsPassed":bool(terminal and terminal["physicalAssertionsPassed"]),
            "remainingResources":len(remaining),"finalAbsent":not remaining,"baselineUnchanged":stable,
            "providerCall":False,"runtimeActivated":False}
    if apply and result["finalAbsent"] and stable:
        exact_record(journal,"cleanup",result)
    return result


def run_fixture(journal,port,spec,tenant,now,*,interrupt_after_readback=False):
    """Private TEST full lifecycle skeleton. The concrete protected port owns
    all ARM requests and time bounds. It cannot be driven by caller paths."""
    require(type(interrupt_after_readback) is bool and journal.get("plan") is None)
    initial=port.resources()
    require(set(initial)==set(ORDER) and all(value is None for value in initial.values()) and port.deployment_absent())
    baseline=checked_baseline(port.baseline_digest())
    plan=exact_plan(spec,baseline)
    exact_record(journal,"plan",plan)
    planned=False
    result=None
    try:
        try:port.deploy_once()
        except (OSError,RuntimeError):pass
        port.await_exact_deployment(spec.ids)
        identity=checked_created(port.resources(),spec,tenant,port.roles_for_new_identity())
        exact_record(journal,"created",created_record(plan,identity))
        require(port.baseline_digest()==baseline and port.executions()==[])
        if interrupt_after_readback:
            planned=True;raise PlannedInterruption()
        # Fresh complete ownership proof immediately before one no-override
        # job start. Durable intent means a lost response is never repeated.
        require(checked_created(port.resources(),spec,tenant,port.roles(identity["principal"]))==identity)
        require(journal.get("start-intent") is None and port.executions()==[])
        exact_record(journal,"start-intent",{"schema":1,"run":spec.run,"source":spec.source,"attemptedUtc":utc_stamp(now())})
        try:port.start_once()
        except (OSError,RuntimeError):pass
    except PlannedInterruption:
        require(planned)
    finally:
        # Complete creation proof is required even after an ARM failure;
        # never delete a partial resource set by its expected name alone.
        if journal.get("created") is not None:
            identity=check_creation_record(journal,plan)
            result=cleanup(journal,plan,port,spec,tenant,identity,apply=True)
    require(result is not None and result["finalAbsent"] and result["baselineUnchanged"])
    require((planned and not result["oneExecution"]) or (not planned and result["physicalAssertionsPassed"]))
    return {**result,"plannedInterruptionAfterReadback":planned}


def reconcile_fixture(journal,port,spec,tenant,*,apply):
    """The caller already verified the exact original terminal workflow/run."""
    plan=journal.get("plan")
    require(isinstance(plan,dict) and plan==exact_plan(spec,plan["baselineSha256"]))
    if journal.get("created") is None:
        initial=port.resources()
        require(set(initial)==set(ORDER))
        if all(value is None for value in initial.values()) and port.deployment_absent():
            require(journal.get("start-intent") is None and journal.get("terminal") is None)
            return {"scenario":"notice-hosted","run":plan["run"],"source":plan["source"],
                    "createdFourVerified":False,"oneExecution":False,"physicalAssertionsPassed":False,
                    "remainingResources":0,"finalAbsent":True,
                    "baselineUnchanged":port.baseline_digest()==plan["baselineSha256"],"providerCall":False,
                    "runtimeActivated":False}
        # Lost runner between completed ARM deployment and its first private
        # creation receipt: re-prove exact output and all owned resources.
        # Partial/foreign state remains untouched.
        require(journal.get("start-intent") is None and journal.get("terminal") is None)
        port.await_exact_deployment(spec.ids)
        identity=checked_created(initial,spec,tenant,port.roles_for_new_identity())
        if apply:exact_record(journal,"created",created_record(plan,identity))
    else:identity=check_creation_record(journal,plan)
    return cleanup(journal,plan,port,spec,tenant,identity,apply=apply)
