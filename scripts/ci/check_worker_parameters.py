"""IM-111 (#17). Offline checks for the private ARM worker parameters."""
import json
import os
import re
import sys

FIELDS = {"mode", "guardKey", "operatorKey", "configurationVersion",
          "serverDigest", "destinationAliases", "destinationGroups"}


def require(condition, stage):
    if not condition:
        raise ValueError(stage)


def unique(items):
    result = {}
    for name, value in items:
        require(name not in result, "duplicate JSON field")
        result[name] = value
    return result


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def check_aliases(aliases):
    require(isinstance(aliases, list) and aliases, "destination inventory")
    for alias in aliases:
        # The environment provider converts double underscores into nested paths
        # and compares configuration names without regard to case.
        require(matches("[0-9A-Za-z_.-]{1,128}", alias) and "__" not in alias
                and not alias.endswith("_"), "destination key")
    require(len({name.lower() for name in aliases}) == len(aliases), "destination keys")


def route_settings():
    """Shared nonsecret Dispatcher references for installation and Edge staging."""
    version = os.environ["DIRECT_CONFIGURATION_VERSION"]
    aliases = json.loads(os.environ["DIRECT_DESTINATION_ALIASES"])
    require(matches("[0-9A-Za-z_.-]{1,128}", version), "Invalid configuration version.")
    check_aliases(aliases)
    return version, aliases


def check(parameters, *, mode, image, version):
    """Bind a private parameter set to an independently checked release and intended mode."""
    require(isinstance(parameters, dict) and parameters.keys() == FIELDS, "parameter inventory")
    require(mode in ("standby", "operator", "worker") and parameters["mode"] == mode, "mode")
    digest = parameters["serverDigest"]
    require(matches("[0-9a-f]{64}", digest)
            and image == "docker.io/niobiumnz/intelliman@sha256:" + digest, "release digest")
    require(matches("[0-9A-Za-z_.-]{1,128}", version)
            and parameters["configurationVersion"] == version, "configuration version")
    require(matches("[0-9a-f]{64}", parameters["guardKey"])
            and matches("[!-~]{32,128}", parameters["operatorKey"])
            and parameters["operatorKey"] != parameters["guardKey"], "independent credentials")

    aliases = parameters["destinationAliases"]
    groups = parameters["destinationGroups"]
    check_aliases(aliases)
    require(isinstance(groups, dict) and set(aliases) == groups.keys(), "destination keys")
    require(all(matches(r"[0-9]{1,32}(-[0-9]{1,32})?@g\.us", v) for v in groups.values())
            and len(set(groups.values())) == len(aliases), "group bindings")


def read(stream):
    data = stream.read(65537)
    require(len(data) <= 65536, "input size")
    raw = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    require(isinstance(raw, dict) and raw.keys() == FIELDS
            and all(isinstance(item, dict) and item.keys() == {"value"} for item in raw.values()),
            "ARM parameter structure")
    return {k: v["value"] for k, v in raw.items()}


if __name__ == "__main__":
    try:
        _, mode, image, version = sys.argv
        check(read(sys.stdin.buffer), mode=mode, image=image, version=version)
    except Exception:
        sys.exit("STOP - private worker parameters rejected. Check the release and private bindings offline.")
    print("PASS - private worker parameter structure and release references match.")
