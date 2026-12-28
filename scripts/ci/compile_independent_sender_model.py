"""Compile-only comparison of old and new one-app stopped models.

The native CI job supplies its pinned Bicep binary. No az CLI, provider
credentials, network request or deployment is used by this script. The only
bundle is a fictional compile-time literal; neither runtime is executed.
"""
from copy import deepcopy
from pathlib import Path
import json
import subprocess
import sys
import tempfile

from prepared_sender_standby import template as old_template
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
    subprocess.run([str(compiler), "build", str(filename), "--outfile", str(output)],
                   check=True, stdin=subprocess.DEVNULL, timeout=60)
    return json.loads(output.read_bytes())


def compare(old, new):
    old, new = deepcopy(old), deepcopy(new)
    for model in (old, new):
        require(set(model) == {"$schema", "contentVersion", "metadata", "parameters", "variables", "resources"}
                and len(model["resources"]) == 1
                and model["resources"][0]["type"] == "Microsoft.App/containerApps"
                and model["resources"][0]["apiVersion"] == "2025-07-01"
                and model["variables"]["consuming"] is False
                and model["variables"]["queue"] == "dispatchpostcommand"
                and model["parameters"]["mode"]["allowedValues"] == ["standby"])
        model["metadata"]["_generator"].pop("templateHash")
    require(old["parameters"].pop("configurationVersion")["type"] == "string"
            and new["parameters"].pop("senderPolicy")["type"] == "secureObject")
    for field in ("policyRoutes", "legacyAliases", "legacySecrets", "legacyEnvironment", "legacyMeta"):
        require(field in new["variables"] and field not in old["variables"])
        new["variables"].pop(field)
    old_props = old["resources"][0]["properties"]
    new_props = new["resources"][0]["properties"]
    old_env = old_props["template"]["containers"][0].pop("env")
    new_env = new_props["template"]["containers"][0].pop("env")
    old_secrets = old_props["configuration"].pop("secrets")
    new_secrets = new_props["configuration"].pop("secrets")
    # The current pinned compiler emits an ARM flatten/createArray expression
    # for the env spread and concat for native secretRefs. Require the exact
    # additions, not substring presence while dropping unrelated env/authority.
    replace = "createObject('name', 'Intelliman__RoutingRevision', 'value', parameters('configurationVersion'))"
    owned = ("createObject('name', 'Intelliman__Relay__QueueContract', 'value', 'SourcePublicationV3'), "
             "createObject('name', 'Intelliman__SenderRoutingRevision', 'value', parameters('senderPolicy').revision)")
    tail = ", variables('destinations')))]"
    extra = ", variables('destinations'), variables('policyRoutes'), variables('legacyMeta'), variables('legacyEnvironment')))]"
    require(isinstance(old_env, str) and old_env.count(replace) == 1 and old_env.endswith(tail)
            and isinstance(old_secrets, str) and old_secrets.endswith(")]") and old == new)
    expected_env = old_env[:-len(tail)].replace(replace, owned) + extra
    expected_secrets = old_secrets[:-2] + ", variables('legacySecrets'))]"
    require(new_env == expected_env and new_secrets == expected_secrets)


def main(compiler):
    compiler = Path(compiler).resolve(strict=True)
    source = (Path(__file__).resolve().parents[2] / "src/Intelliman.AppHost/CatalogWorkerProd.bicep").read_text()
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        for stage in ("TEST", "PROD"):
            old = compiled(compiler, root / (stage + "-legacy"), old_template(source, stage))
            new = compiled(compiler, root / (stage + "-independent"), independent.template(source, stage))
            compare(old, new)
    print("Compiled independent stopped sender: both role-local configuration projections preserve the other existing ARM model fields. No deployment.")


if __name__ == "__main__":
    main(sys.argv[1])
