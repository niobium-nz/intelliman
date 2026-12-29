"""Compile-only comparison of old and new one-app stopped models.

The native CI job supplies its pinned Bicep binary. No az CLI, provider
credentials, network request or deployment is used by this script. The only
bundle is a fictional compile-time literal; neither runtime is executed.
"""
from copy import deepcopy
import hashlib
from pathlib import Path
import json
import subprocess
import sys
import tempfile

from prepared_sender_standby import (COMPILED_CONTRACT, canonical, compiled_contract,
                                    template as old_template)
from prepared_routing import unique
from checked_release_pin import IMAGE, SENDER_FILES, role_normalized, sender_record
import independent_sender_policy as independent


def require(condition):
    if not condition:
        raise ValueError("Independent stopped sender compiled-model comparison failed.")


def compiled(compiler, directory, source):
    directory.mkdir()
    filename = directory / "sender.bicep"
    filename.write_text(source)
    (directory / "catalog-worker-bundle.cjs").write_text("// fictional compile only\n")
    output = directory / "sender.json"
    subprocess.run([str(compiler), "build", str(filename), "--no-restore", "--outfile", str(output)],
                   check=True, stdin=subprocess.DEVNULL, timeout=60)
    return json.loads(output.read_bytes(), object_pairs_hook=unique)


# Exact output of the already pinned official Bicep 0.49.2 (b34271ac51)
# for the existing independently compiled TEST and PROD stopped templates.
# These five expressions are identical in both stages. Presence alone is
# insufficient: the expression determines which private route/group value
# will be projected into the exact environment path/reference.
V3_EXPRESSIONS = {'legacyAliases': "[if(equals(parameters('senderPolicy').retainedLegacy, null()), createArray(), "
                  "map(items(parameters('senderPolicy').retainedLegacy.destinationGroups), lambda('entry', "
                  "lambdaVariables('entry').key)))]",
 'legacyEnvironment': "[map(range(0, length(variables('legacyAliases'))), lambda('index', createObject('name', "
                      "format('Intelliman__LegacyDispatch__Destinations__{0}__GroupId', "
                      "variables('legacyAliases')[lambdaVariables('index')]), 'secretRef', "
                      "format('legacy-destination-{0}', lambdaVariables('index')))))]",
 'legacyMeta': "[if(equals(parameters('senderPolicy').retainedLegacy, null()), createArray(), "
               "createArray(createObject('name', 'Intelliman__LegacyDispatch__RoutingRevision', 'value', "
               "parameters('senderPolicy').retainedLegacy.routingRevision), createObject('name', "
               "'Intelliman__LegacyDispatch__AccountAlias', 'value', "
               "parameters('senderPolicy').retainedLegacy.accountAlias)))]",
 'legacySecrets': "[map(range(0, length(variables('legacyAliases'))), lambda('index', createObject('name', "
                  "format('legacy-destination-{0}', lambdaVariables('index')), 'value', "
                  "parameters('senderPolicy').retainedLegacy.destinationGroups[variables('legacyAliases')[lambdaVariables('index')]])))]",
 'policyRoutes': "[flatten(map(parameters('senderPolicy').routes, lambda('route', map(range(0, "
                 "length(lambdaVariables('route').destinations)), lambda('index', createObject('name', "
                 "format('Intelliman__SenderRoutes__{0}__{1}__Destinations__{2}', lambdaVariables('route').provider, "
                 "lambdaVariables('route').sourceId, lambdaVariables('index')), 'value', "
                 "lambdaVariables('route').destinations[lambdaVariables('index')]))))))]"}


def legacy_contract(stage):
    expected = json.loads(COMPILED_CONTRACT.read_bytes(), object_pairs_hook=unique)
    require(stage in ("TEST", "PROD") and set(expected) == {"TEST", "PROD"})
    return expected[stage]


def independent_contract(legacy):
    """Derive the exact normalized new model from the frozen old model."""
    value = deepcopy(legacy)
    params = value["parameters"]
    require(params.pop("configurationVersion") == {"type":"string","minLength":1,"maxLength":128}
            and "senderPolicy" not in params)
    params["senderPolicy"] = {"type":"secureObject"}
    variables = value["variables"]
    require(not set(V3_EXPRESSIONS).intersection(variables))
    variables.update(V3_EXPRESSIONS)
    props = value["resources"][0]["properties"]
    container = props["template"]["containers"][0]
    old_env = container["env"]
    old_secrets = props["configuration"]["secrets"]
    replace = "createObject('name', 'Intelliman__RoutingRevision', 'value', parameters('configurationVersion'))"
    owned = ("createObject('name', 'Intelliman__Relay__QueueContract', 'value', 'SourcePublicationV3'), "
             "createObject('name', 'Intelliman__SenderRoutingRevision', 'value', parameters('senderPolicy').revision)")
    tail = ", variables('destinations')))]"
    extra = ", variables('destinations'), variables('policyRoutes'), variables('legacyMeta'), variables('legacyEnvironment')))]"
    require(isinstance(old_env, str) and old_env.count(replace)==1 and old_env.endswith(tail)
            and isinstance(old_secrets,str) and old_secrets.endswith(")]"))
    container["env"] = old_env[:-len(tail)].replace(replace,owned) + extra
    props["configuration"]["secrets"] = old_secrets[:-2] + ", variables('legacySecrets'))]"
    return value


def compare(old, new, stage, worker):
    """Both compiled models must match the exact independently checked inputs."""
    try:
        require(isinstance(worker, str))
        legacy = legacy_contract(stage)
        require(canonical(compiled_contract(old,worker)) == canonical(legacy)
                and canonical(compiled_contract(new,worker)) == canonical(independent_contract(legacy)))
    except (KeyError,TypeError,AttributeError,IndexError,RuntimeError):
        raise ValueError("Independent stopped sender compiled-model comparison failed.") from None


def checked_compiled_sender_model(model, stage, params, worker):
    """Pure supplied-model/parameter validation, not deployment admission.

    The owning sender still separately verifies actual immutable image,
    approved private configuration/account/ref values, runtime worker,
    current exhaustive stopped native evidence and authority. No provider
    call, secret acquisition or writer is performed here.
    """
    try:
        require(isinstance(worker,str))
        require(canonical(compiled_contract(model,worker)) == canonical(independent_contract(legacy_contract(stage))))
        values = params["parameters"]
        require(set(values)==set(model["parameters"])
                and all(isinstance(row,dict) and set(row)=={"value"} for row in values.values()))
        selected = {key:row["value"] for key,row in values.items()}
        expected = independent.parameters(selected["binding"],selected["senderPolicy"],selected["serverDigest"],
            {key:selected[key] for key in ("guardKey","operatorKey")},stage)
        require(canonical(params) == canonical(expected))
        return model
    except (KeyError,TypeError,AttributeError,IndexError,RuntimeError):
        raise ValueError("Independent stopped sender compiled-model comparison failed.") from None


def checked_sender_release_model(raw_record, model, stage, params, worker):
    """Bind supplied canonical sender role record to the exact stopped model.

    The raw input is supplied, not an acquired protected pin. The caller
    separately qualifies source/receipt/current role custody, actual values,
    effective authority and actual native stopped state before any writer.
    Return only fixed flags and public record fields, never private inputs.
    """
    try:
        require(stage in ("TEST", "PROD"))
        target = "sender-" + stage.lower()
        record = sender_record(raw_record, target)
        require(params["parameters"]["serverDigest"] == {"value": record["image"].removeprefix(IMAGE + "@sha256:")})
        checked_compiled_sender_model(model, stage, params, worker)
        return {"role": "sender", "environment": stage, "queueContract": independent.CONTRACT,
                "recordPath": SENDER_FILES[target][0], "suppliedRecordSha256": hashlib.sha256(raw_record).hexdigest(),
                "suppliedReleaseSource": record["source"], "suppliedReleaseRun": record["run"],
                "suppliedReleaseAttempt": record["attempt"], "suppliedImage": record["image"],
                "suppliedStoppedModelMatches": True, "protectedRecordVerified": False,
                "actualPrivateBindingVerified": False, "actualImageCapabilityVerified": False,
                "nativeInventoryComplete": False, "currentStoppedStateVerified": False,
                "writerAuthorized": False, "activation": False}
    except (KeyError, TypeError, AttributeError, IndexError, RuntimeError):
        raise ValueError("Independent stopped sender compiled-model comparison failed.") from None


def invented_parameters(stage, *, retained=False):
    binding = {"environment":stage, "accountAlias":"fixture-sender", "slot":"im-"+"1"*32,
               "accountFingerprint":"2"*64, "destinationGroups":{"north":"123@g.us","south":"456@g.us"}}
    selected = {"revision":"fixture-policy", "routes":[{"provider":"FacebookPage","sourceId":"fixture-page",
                 "destinations":["south","north"]}], "retainedLegacy":None}
    if retained:
        selected["retainedLegacy"]={"routingRevision":"fixture-old","accountAlias":"fixture-sender",
                                    "destinationGroups":{"historic":"789@g.us"}}
    return independent.parameters(binding,selected,"3"*64,{"guardKey":"4"*64,"operatorKey":"5"*64},stage)


def invented_release(stage):
    """Fictional record bytes only, never a selected/deployed role record."""
    return role_normalized({"source":"1"*40, "run":1, "attempt":1, "image":IMAGE+"@sha256:"+"3"*64,
        "image_id":"sha256:"+"2"*64, "role":"sender", "environment":stage,
        "queueContract":independent.CONTRACT}, "sender-"+stage.lower())


def main(compiler):
    compiler = Path(compiler).resolve(strict=True)
    source = (Path(__file__).resolve().parents[2] / "src/Intelliman.AppHost/CatalogWorkerProd.bicep").read_text()
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        for stage in ("TEST", "PROD"):
            old = compiled(compiler, root / (stage + "-legacy"), old_template(source, stage))
            new = compiled(compiler, root / (stage + "-independent"), independent.template(source, stage))
            compare(old, new, stage, "// fictional compile only\n")
            for retained in (False, True):
                checked_sender_release_model(invented_release(stage), new, stage,
                    invented_parameters(stage, retained=retained), "// fictional compile only\n")
    print("Compiled independent stopped sender: exact checked legacy baseline, all five v3 route/ref expressions, secure parameter and exact supplied role-image/parameter shape. No deployment.")


if __name__ == "__main__":
    main(sys.argv[1])
