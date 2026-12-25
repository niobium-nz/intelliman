"""Source-only state machine for a stable native TEST health transition guardian.

The guardian must be enrolled once outside all replaceable controller versions.
This module intentionally exposes no production, shell, process, filesystem or
remote execution adapter. Its port will be the fixed, independently verified
host lifecycle boundary; fictional tests must not be called native acceptance.
"""
from datetime import timedelta
import hashlib
import re

from edge_control import checked_health, NUMBER, SHA, TTL, stamp, utc_stamp
from package_native_health import require, canonical, TRANSITION_ID

HEX = re.compile(r"[a-f0-9]{64}")
REQUEST_ID = re.compile(r"g-[a-f0-9]{64}")
FLOOR = 12_500_000_000
FIELDS = {"source","packageSha256","manifestSha256"}
EVENTS = ("intent","switch","candidate-proof","rollback-intent","rollback","prior-proof","complete")


def version(value):
    require(isinstance(value,dict) and set(value)==FIELDS
            and isinstance(value["source"],str) and SHA.fullmatch(value["source"])
            and all(isinstance(value[key],str) and HEX.fullmatch(value[key]) for key in FIELDS-{"source"}))
    return value


def request_id(plan):
    return "g-"+hashlib.sha256(b"intelliman/native-health-guardian/v1\n"+canonical(plan)).hexdigest()


def make_plan(run, prior, candidate, now, *, rollback_of=None):
    require(isinstance(run,str) and NUMBER.fullmatch(run))
    prior,candidate=version(prior),version(candidate)
    require(prior["source"]!=candidate["source"] and
            (rollback_of is None or isinstance(rollback_of,str) and REQUEST_ID.fullmatch(rollback_of)))
    body={"schema":1,"environment":"TEST","run":run,
          "operation":"switch-health-controller" if rollback_of is None else "rollback-health-controller",
          "rollbackOfRequest":rollback_of,
          "prior":prior,"candidate":candidate,"createdUtc":utc_stamp(now),
          "expiresUtc":utc_stamp(now+timedelta(seconds=TTL))}
    return {**body,"requestId":request_id(body)}


def checked_plan(plan):
    require(isinstance(plan,dict) and set(plan)=={"schema","environment","run","operation","prior","candidate",
                                                 "createdUtc","expiresUtc","requestId","rollbackOfRequest"})
    require(type(plan["schema"]) is int and plan["schema"]==1 and plan["environment"]=="TEST"
            and plan["operation"] in ("switch-health-controller","rollback-health-controller"))
    require(plan==make_plan(plan["run"],plan["prior"],plan["candidate"],stamp(plan["createdUtc"]),rollback_of=plan["rollbackOfRequest"]))
    return plan


def admitted_time(plan,now):
    utc_stamp(now)
    return stamp(plan["createdUtc"])-timedelta(seconds=30)<=now<stamp(plan["expiresUtc"])


def scoped_observation(port,plan):
    observed=port.observe()
    require(isinstance(observed,dict) and set(observed)=={"current","health","guardianVerified","ownedLifecycleLock"}
            and observed["guardianVerified"] is True and observed["ownedLifecycleLock"] is True)
    current=version(observed["current"])
    require(current in (plan["prior"],plan["candidate"]))
    health=checked_health(observed["health"],"TEST")
    require(health["allOwnedPodsStopped"] and health["additionalPodCount"]==0
            and health["graphFreeBytes"]>=FLOOR)
    # The immutable local release manifest and retained archive of both
    # versions must independently agree; a remote name or symlink is insufficient.
    for name in ("prior","candidate"):
        require(port.verified_version(plan[name])==plan[name])
    return current


def exact_event(journal, key, value):
    require(key in EVENTS)
    observed=journal.get(key)
    if observed is None:
        try:journal.create(key,value)
        except (OSError,RuntimeError):pass
        observed=journal.get(key)
    require(observed==value)
    return observed


def transition(value,before,after,rollback_of):
    require(isinstance(value,dict) and set(value)=={"transitionId","operation","current","previous",
                                                  "rollbackOf","unitChanged","runtimeActivated"}
            and isinstance(value["transitionId"],str) and TRANSITION_ID.fullmatch(value["transitionId"])
            and value["operation"]==("switch" if rollback_of is None else "rollback")
            and value["previous"]==before and value["current"]==after and value["rollbackOf"]==rollback_of
            and value["unitChanged"] is False and value["runtimeActivated"] is False)
    return value


def proof(value,plan,expected):
    # A known failure of the *verified exact* candidate process is different
    # from timeout, unavailable health or unidentified process custody. Only a
    # confirmed exited failure merits automatic rollback.
    require(isinstance(value,dict) and set(value)=={"requestId","version","status","processExited",
                                                  "sourceVerified","readOnly","providerContact","mutations"}
            and value["requestId"]==plan["requestId"] and value["version"]==expected
            and value["status"] in ("passed","failed","unconfirmed")
            and type(value["processExited"]) is bool and value["sourceVerified"] is True
            and value["readOnly"] is True and value["providerContact"] is False
            and type(value["mutations"]) is int and value["mutations"]==0)
    require(value["status"]=="unconfirmed" or value["processExited"])
    return value


def original_transition(port,plan):
    ref=port.explicit_rollback_origin(plan) if plan["rollbackOfRequest"] is not None else None
    require((ref is None)==(plan["rollbackOfRequest"] is None))
    if ref is not None:require(isinstance(ref,str) and TRANSITION_ID.fullmatch(ref))
    return ref


def verified_status(plan):
    return "candidate-verified" if plan["rollbackOfRequest"] is None else "explicit-rollback-verified"


def outcome(plan,current,status):
    require(current in (plan["prior"],plan["candidate"]))
    return {"requestId":plan["requestId"],"current":current,"status":status,
            "unitChanged":False,"runtimeActivated":False,"providerContact":False}


def guard(journal,port,plan,now,*,apply=False):
    """Process one exact TEST transition. No repeat of an uncertain mutation.

    Contract: the independently pinned stable host guardian holds the single
    lifecycle lock across this function. Its trusted port independently verifies
    exact manifests, the installed immutable guardian, existing unit bytes and
    both stopped owned graphs. `proof` invokes only the fixed read-only candidate
    health self-check and observes its actual exit, never account/relay code.
    `switch_evidence`/ `rollback_evidence` are independent exact journal/link
    readbacks, not a second invocation of the atomic change operation.

    Read-only inspect is always safe. A new switch is allowed only inside its
    original bounded request. A failed, known-complete candidate may be restored
    within the same registered window; expired or uncertain transitions remain
    inspectable but never authorize a new action. Neither archive is retired.
    """
    require(type(apply) is bool)
    plan=checked_plan(plan)
    current=scoped_observation(port,plan)
    prior,candidate=plan["prior"],plan["candidate"]
    origin=original_transition(port,plan)
    intent=journal.get("intent")
    if intent is None:
        require(current==prior and all(journal.get(event) is None for event in EVENTS[1:]))
        if not apply or not admitted_time(plan,now()):return outcome(plan,current,"not-started")
        exact_event(journal,"intent",plan)
        require(scoped_observation(port,plan)==prior and admitted_time(plan,now()))
        try:port.switch_once(plan)
        except (OSError,RuntimeError):pass
        current=scoped_observation(port,plan)
    else:require(intent==plan)
    if current==prior and journal.get("switch") is None:
        # The exact original intent already exists. No inference that the
        # switch call never happened, and no repeat or new candidate action.
        require(all(journal.get(event) is None for event in EVENTS[2:]))
        return outcome(plan,current,"switch-unconfirmed")

    switched=transition(port.switch_evidence(plan),prior,candidate,origin)
    existing=journal.get("switch")
    if existing is None:
        require(current==candidate)
        if not apply:return outcome(plan,current,"switched-unverified")
        exact_event(journal,"switch",switched)
    else:require(existing==switched)

    # A completed marker alone cannot assert success: verify the exact
    # candidate/rollback proof and independently read the current link again.
    completed=journal.get("complete")
    if completed is not None:
        require(journal.get("candidate-proof") is not None)

    checked=journal.get("candidate-proof")
    if checked is None:
        require(current==candidate and journal.get("rollback-intent") is None)
        if not apply:return outcome(plan,current,"switched-unverified")
        checked=proof(port.prove(plan,candidate),plan,candidate)
        if checked["status"]=="unconfirmed":
            require(completed is None)
            return outcome(plan,current,"candidate-unconfirmed")
        exact_event(journal,"candidate-proof",checked)
    else:checked=proof(checked,plan,candidate)
    if checked["status"]=="passed":
        require(current==candidate and journal.get("rollback-intent") is None
                and journal.get("rollback") is None and journal.get("prior-proof") is None)
        result=outcome(plan,current,verified_status(plan))
        require(scoped_observation(port,plan)==candidate)
        if completed is not None:require(completed==result)
        return exact_event(journal,"complete",result) if apply else result

    require(checked["status"]=="failed")
    if origin is not None:
        # This was already an explicit, exact rollback of the previous
        # successful switch. Never silently reverse a rollback-of-rollback.
        require(current==candidate and completed is None and
                all(journal.get(event) is None for event in ("rollback-intent","rollback","prior-proof")))
        return outcome(plan,current,"candidate-failed-held")
    restore={"requestId":plan["requestId"],"rollbackOf":switched["transitionId"],
             "previous":candidate,"restore":prior}
    pending=journal.get("rollback-intent")
    if completed is not None:
        require(pending is not None and journal.get("rollback") is not None and journal.get("prior-proof") is not None)
    if pending is None:
        require(current==candidate and journal.get("rollback") is None and journal.get("prior-proof") is None)
        if not apply or not admitted_time(plan,now()):
            return outcome(plan,current,"candidate-failed-held")
        exact_event(journal,"rollback-intent",restore)
        require(scoped_observation(port,plan)==candidate and admitted_time(plan,now()))
        try:port.rollback_once(plan,switched["transitionId"])
        except (OSError,RuntimeError):pass
        current=scoped_observation(port,plan)
    else:require(pending==restore)
    if current==candidate:
        require(journal.get("rollback") is None and journal.get("prior-proof") is None)
        return outcome(plan,current,"rollback-unconfirmed")

    restored=transition(port.rollback_evidence(plan,switched["transitionId"]),candidate,prior,switched["transitionId"])
    existing=journal.get("rollback")
    if existing is None:
        if not apply:return outcome(plan,current,"restored-unverified")
        exact_event(journal,"rollback",restored)
    else:require(existing==restored)
    checked=journal.get("prior-proof")
    if checked is None:
        if not apply:return outcome(plan,current,"restored-unverified")
        checked=proof(port.prove(plan,prior),plan,prior)
        if checked["status"]=="unconfirmed":return outcome(plan,current,"restored-unconfirmed")
        exact_event(journal,"prior-proof",checked)
    else:checked=proof(checked,plan,prior)
    require(scoped_observation(port,plan)==prior)
    if checked["status"]!="passed":
        require(completed is None)
        return outcome(plan,current,"restore-check-failed-held")
    result=outcome(plan,current,"restored-verified")
    if completed is not None:require(completed==result)
    return exact_event(journal,"complete",result) if apply else result


def verify_terminal_custody(journal,port,plan,result):
    """Read-only terminal source proof, even when ordinary workload is active.

    A finished update must not prevent the normal metadata-only health
    observation from reporting running or unhealthy pods. Stopped/capacity
    admission applied to the original mutation, not ongoing health reporting.
    No switch, process proof, journal creation or rollback occurs here.
    """
    checked_plan(plan)
    observed=port.observe()
    require(isinstance(observed,dict) and observed["guardianVerified"] is True
            and observed["ownedLifecycleLock"] is True and observed["current"]==result["current"])
    checked_health(observed["health"],"TEST")
    prior,candidate=plan["prior"],plan["candidate"]
    for target in (prior,candidate):require(port.verified_version(target)==target)
    if result==outcome(plan,prior,"not-started-expired"):
        require(all(journal.get(event) is None for event in EVENTS))
        return result
    require(journal.get("intent")==plan and journal.get("complete")==result)
    origin=original_transition(port,plan)
    sw=transition(port.switch_evidence(plan),prior,candidate,origin)
    require(journal.get("switch")==sw)
    candidate_proof=proof(journal.get("candidate-proof"),plan,candidate)
    if result==outcome(plan,candidate,verified_status(plan)):
        require(candidate_proof["status"]=="passed" and
                all(journal.get(event) is None for event in ("rollback-intent","rollback","prior-proof")))
        return result
    require(origin is None and result==outcome(plan,prior,"restored-verified") and candidate_proof["status"]=="failed")
    restore={"requestId":plan["requestId"],"rollbackOf":sw["transitionId"],"previous":candidate,"restore":prior}
    require(journal.get("rollback-intent")==restore)
    rb=transition(port.rollback_evidence(plan,sw["transitionId"]),candidate,prior,sw["transitionId"])
    require(journal.get("rollback")==rb and proof(journal.get("prior-proof"),plan,prior)["status"]=="passed")
    return result
