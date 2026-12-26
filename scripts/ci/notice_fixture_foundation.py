"""Dedicated synthetic TEST fixture foundation: no role assignment or data operations."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace

import azure_test as azure
from azure_onboarding_window import require_scope
from azure_notice_fixture_lifecycle import stable_baseline
from prepared_routing import unique

STORAGE = "Microsoft.Storage/storageAccounts/intellimanfixturetest"
IDENTITY = "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-notice-fixture-test"
PURPOSE = "intelliman-notice-fixture-test"
NAME = "intelliman-test-notice-fixture-foundation"
ROLE = "0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3"
GUID = re.compile(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}")
MODEL = Path(__file__).resolve().parents[1] / "direct/notice-fixture-foundation/foundation.json"
SETTINGS = {"supportsHttpsTrafficOnly": True, "minimumTlsVersion": "TLS1_2",
            "allowSharedKeyAccess": False, "allowBlobPublicAccess": False,
            "defaultToOAuthAuthentication": True, "accessTier": "Hot", "publicNetworkAccess": "Enabled"}
OPS = ("preview", "install", "inspect", "verify-grant")


def require(ok):
    if not ok:
        raise ValueError("Dedicated TEST foundation verification refused.")


def guid(value):
    require(isinstance(value, str) and GUID.fullmatch(value.lower()))
    return value.lower()


def paths(scope):
    require(isinstance(scope,str) and re.fullmatch(r"/subscriptions/"+GUID.pattern+r"/resourceGroups/rg-intelliman-test/providers/",scope,re.IGNORECASE))
    return {"storage": scope + STORAGE, "identity": scope + IDENTITY}


def model(path):
    # Exact source model, no parameter acceptance or arbitrary resources.
    expected = {"$schema":"https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#",
                "contentVersion":"1.0.0.0","resources":[
                    {"type":"Microsoft.Storage/storageAccounts","apiVersion":"2024-01-01",
                     "name":"intellimanfixturetest","location":"westus2","kind":"StorageV2",
                     "sku":{"name":"Standard_LRS"},"tags":{"purpose":PURPOSE},"properties":SETTINGS},
                    {"type":"Microsoft.ManagedIdentity/userAssignedIdentities","apiVersion":"2024-11-30",
                     "name":PURPOSE,"location":"westus2","tags":{"purpose":PURPOSE}}]}
    require(not path.is_symlink() and json.loads(path.read_text(),object_pairs_hook=unique) == expected)


def inventory(scope):
    ids = paths(scope)
    all_ids = azure.inventory()
    require(all(i.startswith(scope.lower()) for i in all_ids))
    present = {key for key,identity in ids.items() if identity.lower() in all_ids}
    require(present in (set(), set(ids)))
    return bool(present)


def child_inventory(scope,allowed_table=None):
    # ARM management-plane child-resource lists only. Never list blobs,
    # queue messages or table entities, and never read payload or keys.
    account=paths(scope)["storage"]
    tables=account+"/tableServices/default/tables"
    if allowed_table is not None:
        require(isinstance(allowed_table,str) and re.fullmatch(re.escape(tables)+r"/im124h[a-f0-9]{16}",allowed_table))
    rows=azure.get_list(tables,"2024-01-01")
    require(isinstance(rows,list) and len(rows)<=1)
    for row in rows:
        require(allowed_table is not None and row["id"].lower()==allowed_table.lower()
                and row["name"].split("/")[-1]==allowed_table.rsplit("/",1)[-1]
                and row["type"].lower()=="microsoft.storage/storageaccounts/tableservices/tables")
    for relative in ("/blobServices/default/containers","/queueServices/default/queues","/fileServices/default/shares"):
        require(azure.get_list(account+relative,"2024-01-01")==[])
    return len(rows)


def readback(scope):
    ids = paths(scope)
    storage = azure.read_resource(ids["storage"], "2024-01-01")
    identity = azure.read_resource(ids["identity"], "2024-11-30")
    for row, expected in ((storage, ids["storage"]), (identity, ids["identity"])):
        require(row["id"].lower() == expected.lower() and row["location"].lower().replace(" ", "") == "westus2"
                and row.get("tags") == {"purpose": PURPOSE})
    props = storage["properties"]
    require(storage["kind"] == "StorageV2" and storage["sku"]["name"] == "Standard_LRS"
            and props["provisioningState"] == "Succeeded"
            and all(props.get(key) == value for key, value in SETTINGS.items())
            and not props.get("isHnsEnabled") and not props.get("isSftpEnabled") and not props.get("isNfsV3Enabled")
            and not storage.get("identity"))
    ip = identity["properties"]
    require(guid(ip["tenantId"]) == guid(os.environ["EXPECTED_TENANT"]))
    require(guid(ip["principalId"]) != guid(ip["clientId"]))
    # This identity exists solely for hosted fixture compute; never federate it.
    credential_path = ids["identity"] + "/federatedIdentityCredentials"
    require(azure.get_list(credential_path, "2023-01-31") == [])
    return guid(ip["principalId"])


def check_grants(scope, principal, require_one):
    ids = paths(scope)
    account = ids["storage"].lower()
    subscription = scope.split("/")[2].lower()
    role = "/subscriptions/" + subscription + "/providers/microsoft.authorization/roledefinitions/" + ROLE
    base = ("role", "assignment", "list", "--fill-principal-name", "false",
            "--fill-role-definition-name", "false")
    # Azure CLI rejects --scope together with --all. Scoped inherited
    # observation is exact account/parents only; the already-supported
    # resource-group inventory separately covers child-resource grants.
    # All-subscription assignee-specific listing detects other rights of
    # this one fixture identity, not a directory or payload scan.
    account_rows = azure.az(*base, "--scope", ids["storage"], "--include-inherited")
    group_rows = azure.az(*base, "--resource-group", azure.GROUP, "--all")
    own_rows = azure.az(*base, "--assignee-object-id", principal, "--all")
    def exact(rows, direct_account):
        require(isinstance(rows,list) and len(rows)<=10000)
        found=set()
        for r in rows:
            assignment=r["id"].lower(); location=r["scope"].rstrip("/").lower()
            who=guid(r["principalId"])
            relevant=(location == account or location.startswith(account+"/")) if direct_account else who==principal
            if direct_account and who==principal: relevant=True
            if not direct_account: require(who==principal)
            if not relevant: continue
            require(location==account and who==principal and r["roleDefinitionId"].lower()==role
                    and r.get("principalType")=="ServicePrincipal" and not r.get("condition")
                    and not r.get("conditionVersion") and not r.get("delegatedManagedIdentityResourceId")
                    and assignment.startswith(account+"/providers/microsoft.authorization/roleassignments/")
                    and GUID.fullmatch(assignment.rsplit("/",1)[-1]) and assignment not in found)
            found.add(assignment)
        require(len(found)<=1)
        return found
    first = exact(account_rows, True)
    second = exact(group_rows, True)
    third = exact(own_rows, False)
    require(first == second == third and (not require_one or len(first)==1))
    return len(first)


def available():
    result=azure.az("storage","account","check-name","--name","intellimanfixturetest")
    require(result.get("nameAvailable") is True)


def check_preview(scope, result):
    expected={x.lower() for x in paths(scope).values()}
    require(result.get("status")=="Succeeded" and not result.get("error"))
    seen=set(); created=set()
    for row in result["changes"]:
        rid=row["resourceId"].lower(); kind=row["changeType"]
        require(rid.startswith(scope.lower()) and rid not in seen)
        seen.add(rid)
        if kind=="Create":
            require(rid in expected)
            created.add(rid)
        else:
            require(kind in ("Ignore","NoChange") and rid not in expected)
    require(created==expected)


def baseline(scope):
    # Reuse historical fixture's stopped-cloud, queue-empty, inventory and
    # existing-role fingerprint; exclude precisely our permanent resources,
    # not the historical nonce fixture or arbitrary prefixes.
    return stable_baseline(scope, SimpleNamespace(ids={**paths(scope), "assignment": ""},name=NAME))


PHASES=frozenset(("source-model","test-scope","stopped-baseline","foundation-inventory",
                  "existing-resource-readback","existing-role-readback","existing-child-inventory",
                  "name-availability","provider-validation","provider-what-if","stopped-recheck",
                  "deployment-history","install-recheck","install-submit-readback"))
CODES=frozenset(("AuthorizationFailed","Forbidden","InvalidTemplate","InvalidTemplateDeployment",
                 "InvalidRequestContent","InvalidResourceType","NoRegisteredProviderFound",
                 "MissingSubscriptionRegistration","ResourceNotFound","InvalidResourceReference",
                 "InvalidResourceLocation","InvalidParameter","RequestDisallowedByPolicy",
                 "Conflict","BadRequest","ValidationFailed","StorageAccountAlreadyTaken",
                 "StorageAccountAlreadyExists","AccountNameInvalid","SkuNotAvailable",
                 "SubscriptionNotRegistered","DeploymentFailed"))

class FoundationRefusal(ValueError):
    def __init__(self,phase,operation,error):
        require(phase in PHASES)
        super().__init__("Dedicated isolated TEST foundation refused.")
        message=str(error) if isinstance(error,RuntimeError) else ""
        cli_failure=message.startswith("Azure CLI failed during ")
        self.facts={"status":"foundation-unconfirmed","phase":phase,
                    "operation":operation if operation in OPS else "unrecognized",
                    "azureCliFailure":cli_failure,
                    "azureCodes":sorted(code for code in CODES if re.search(r"\b"+code+r"\b",message)) if cli_failure else [],
                    "writeMayHaveBeenSubmitted":phase=="install-submit-readback",
                    "jobStartRequested":False,"roleChangeRequested":False}
    def public(self):return self.facts

@contextmanager
def phase(name,operation):
    try:yield
    except FoundationRefusal:raise
    except (ValueError,KeyError,RuntimeError,OSError,TypeError,AttributeError) as error:
        # No raw CLI error, private identifiers, model fields or resource
        # responses; retain only a fixed phase and allowlisted service codes.
        raise FoundationRefusal(name,operation,error) from None


def run(operation, path=MODEL):
    with phase("source-model",operation):
        require(operation in OPS and os.environ.get("GITHUB_RUN_ATTEMPT")=="1")
        model(path)
    with phase("test-scope",operation):scope=require_scope("TEST")
    with phase("stopped-baseline",operation):before=baseline(scope)
    with phase("foundation-inventory",operation):present=inventory(scope)
    if present:
        with phase("existing-resource-readback",operation):principal=readback(scope)
        with phase("existing-role-readback",operation):grants=check_grants(scope,principal,operation=="verify-grant")
        with phase("existing-child-inventory",operation):require(child_inventory(scope)==0)
        with phase("stopped-recheck",operation):require(baseline(scope)==before and inventory(scope))
        print(json.dumps({"status":"verified-existing","foundationResources":2,"exactFixtureGrantCount":grants,
                          "created":0,"roleAssignmentsChanged":0,"jobsStarted":0}))
        return
    with phase("foundation-inventory",operation):require(operation in ("preview","install"))
    with phase("name-availability",operation):available()
    args=("--resource-group",azure.GROUP,"--name",NAME,"--mode","Incremental","--validation-level","Provider",
          "--template-file",str(path))
    with phase("provider-validation",operation):
        validation=azure.az("deployment","group","validate",*args)
        props=validation.get("properties")
        require(isinstance(props,dict) and not validation.get("error") and not props.get("error")
                and props.get("provisioningState") in (None,"Succeeded"))
    with phase("provider-what-if",operation):
        check_preview(scope,azure.az("deployment","group","what-if",*args,"--no-pretty-print","--no-prompt",
                                     "--result-format","FullResourcePayloads"))
    with phase("stopped-recheck",operation):require(baseline(scope)==before and not inventory(scope))
    if operation=="preview":
        print(json.dumps({"status":"preview-verified","expectedCreates":2,"created":0,
                          "roleAssignmentsChanged":0,"jobsStarted":0}))
        return
    # No rerun after a submitted or uncertain deployment; check existing history.
    with phase("deployment-history",operation):
        require(azure.az("deployment","group","list","--resource-group",azure.GROUP,
                         "--query","[?name=='"+NAME+"'].name")==[])
    with phase("install-recheck",operation):
        model(path);available()
        require(baseline(scope)==before and not inventory(scope))
    with phase("install-submit-readback",operation):
        result=azure.az("deployment","group","create",*args,"--no-prompt")
        require(result["properties"]["provisioningState"]=="Succeeded")
        require(inventory(scope))
        principal=readback(scope)
        require(check_grants(scope,principal,False)==0 and child_inventory(scope)==0)
        require(baseline(scope)==before)
    print(json.dumps({"status":"installed-verified","foundationResources":2,"created":2,
                      "exactFixtureGrantCount":0,"roleAssignmentsChanged":0,"jobsStarted":0}))


if __name__=="__main__":
    try:
        run(os.environ["OPERATION"])
    except FoundationRefusal as error:
        print(json.dumps(error.public(),sort_keys=True),flush=True)
        sys.exit("STOP - dedicated TEST foundation unconfirmed. Inspect; do not retry a write.")
    except Exception:
        sys.exit("STOP - dedicated TEST foundation unconfirmed. Inspect; do not retry a write.")
