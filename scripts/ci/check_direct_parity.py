"""IM-111 (#17, #185). Compare full Direct exports with the reviewed release models offline."""
from copy import deepcopy
import json
from pathlib import Path
import sys

from azure_direct_preview import TEMPLATE
from azure_state import TABLES as DIRECT_STATE_TABLES, TEMPLATE as TEST_STATE_TEMPLATE
from check_common_hosting_foundation import canonical, check_compiled, read
from check_direct_model import require
from prod_package import PREREQUISITES
from standby_candidate import sha


def check_worker(test, prod):
    # The TEST worker is pinned by the release inspection. Its production
    # counterpart may change only the owner and the existing mount binding.
    expected = deepcopy(test)
    expected["metadata"]["_generator"].pop("templateHash")
    require(expected["variables"]["stage"] == "TEST", "TEST owner")
    expected["variables"]["stage"] = "PROD"
    resources = expected["resources"]
    expression = "[format('{0}/{1}', format('intelliman-aca-{0}', variables('suffix')), 'im102-sender')]"
    volume, = resources["sender"]["properties"]["template"]["volumes"]
    require(resources["mount"]["name"] == expression and volume["storageName"] == "im102-sender",
            "TEST mount")
    resources["mount"]["name"] = expression.replace("im102-sender", "direct-sender-prod")
    volume["storageName"] = "direct-sender-prod"
    check_compiled(prod, expected)


def check_infrastructure(test, prod, prefix):
    # Replace only the exact resource name and quoted ARM references in the
    # pinned prerequisite. Do not rewrite arbitrary labels or the TEST output.
    expected = deepcopy(prod)
    expected["metadata"]["_generator"].pop("templateHash")
    name = prefix + "prod"
    require(expected["resources"][0]["name"] == name, "PROD ownership")
    body = canonical(expected)
    for quote in ('"', "'"):
        body = body.replace(quote + name + quote, quote + prefix + "test" + quote)
    check_compiled(test, json.loads(body))


def check_state(test, prod):
    # The two application tables are owned by the existing storage account.
    # Only that account segment of each exact compiled child name may differ;
    # compare everything else, including the resource order and properties.
    expected = deepcopy(prod)
    expected["metadata"]["_generator"].pop("templateHash")
    resources = expected["resources"]
    require(len(resources) == len(DIRECT_STATE_TABLES), "PROD state table count")
    for resource, table in zip(resources, DIRECT_STATE_TABLES, strict=True):
        name = f"[format('{{0}}/{{1}}/{{2}}', 'intellimanstdprod', 'default', '{table}')]"
        require(resource["name"] == name, "PROD state table ownership")
        resource["name"] = name.replace("'intellimanstdprod'", "'intellimanstdtest'")
    check_compiled(test, expected)


def check_manifests(test, prod, *, access):
    expected = deepcopy(test)
    require(expected["environment"] == "TEST", "manifest owner")
    expected["environment"] = "PROD"
    if not access:
        require(expected["serviceBusNamespace"] == "intelliman-sb-test"
                and expected["storageAccount"] == "intellimanstdtest", "manifest resources")
        expected.update(serviceBusNamespace="intelliman-sb-prod", storageAccount="intellimanstdprod")
    require(canonical(expected) == canonical(prod), "manifest drift")


def verify_pair(root):
    test, prod = root / "TEST", root / "PROD"
    worker = "intelliman-direct.json"
    require(sha((test / worker).read_bytes()) == TEMPLATE[1], "reviewed TEST worker")
    check_worker(read(test / worker), read(prod / worker))
    state_test, state_prod = root / "direct-state-test", root / "direct-state"
    for kind, prefix in (("servicebus", "intelliman-sb-"), ("storage", "intellimanstd")):
        file = f"intelliman-{kind}.json"
        for left, right in ((test, prod), (state_test, state_prod)):
            require(sha((right / file).read_bytes()) == PREREQUISITES["direct-state/" + file],
                    "reviewed PROD " + kind)
            check_infrastructure(read(left / file), read(right / file), prefix)
    file = "intelliman-state.json"
    require(sha((state_test / file).read_bytes()) == TEST_STATE_TEMPLATE[1], "reviewed TEST state")
    require(sha((state_prod / file).read_bytes()) == PREREQUISITES["direct-state/" + file],
            "reviewed PROD state")
    check_state(read(state_test / file), read(state_prod / file))
    check_manifests(read(state_test / "model.json"), read(state_prod / "model.json"), access=False)
    for directory in (root, root / "access"):
        check_manifests(read(directory / "TEST/model.json"), read(directory / "PROD/model.json"),
                        access=directory != root)


if __name__ == "__main__":
    verify_pair(Path(sys.argv[1]))
    print("PASS - Direct worker, bus, storage, state tables and manifests match across owning environments.")
