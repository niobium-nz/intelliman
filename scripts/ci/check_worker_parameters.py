"""IM-111 (#17). Offline checks for the private ARM worker parameters."""
import json
import os
import re
import sys
from urllib.parse import urlsplit

AUDIENCE = "api://AzureADTokenExchange"
PURPOSES = ("storage", "publisher")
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


def expected_trust(raw):
    """Parse the same approved binding pair for ARM inspection and host projection."""
    def check_binding(ok, reason):
        if not ok:
            raise RuntimeError(reason)

    if not raw:
        return {}
    settings = json.loads(raw, object_pairs_hook=unique)
    check_binding(isinstance(settings, dict) and set(settings) == set(PURPOSES), "Unexpected federation settings.")
    for value in settings.values():
        check_binding(isinstance(value, dict) and set(value) == {"issuer", "subject"}
                      and all(isinstance(v, str) and 1 <= len(v) <= 600 and v.isprintable()
                              and v == v.strip() and "*" not in v for v in value.values()),
                      "Invalid issuer or subject.")
        issuer = value["issuer"]
        url = urlsplit(issuer)
        check_binding(url.scheme == "https" and url.hostname and not any(c in issuer for c in "?#\\ ")
                      and not re.search(r"%(?![0-9a-fA-F]{2})", issuer)
                      and ("[" not in url.netloc or re.fullmatch(r"\[[^\]]+\](?::[0-9]+)?", url.netloc))
                      and not url.netloc.endswith(":") and url.port != 0
                      and url.username is None and url.password is None, "Invalid issuer.")
    check_binding(settings["storage"]["subject"] != settings["publisher"]["subject"],
                  "Edge workload subjects must be distinct.")
    return settings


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


PRIVATE_SENDER_KEYS = ("DESTINATION_GROUPS", "SENDER_GUARD_KEY", "SENDER_OPERATOR_KEY",
                       "DIRECT_DESTINATION_GROUPS", "DIRECT_GUARD_KEY", "DIRECT_OPERATOR_KEY")


def compatible_env(name, legacy, *, pop=False):
    read = os.environ.pop if pop else os.environ.get
    current, previous = read(name, ""), read(legacy, "")
    require(not (current and previous) or current == previous, "Conflicting old and new settings.")
    return current or previous


def check_revision(version):
    require(matches("[0-9A-Za-z_.-]{1,128}", version), "Invalid routing revision.")
    return version


def group_aliases(groups):
    require(isinstance(groups, dict), "destination groups")
    aliases = list(groups)
    check_aliases(aliases)
    require(all(matches(r"[0-9]{1,32}(-[0-9]{1,32})?@g\.us", group) for group in groups.values())
            and len(set(groups.values())) == len(aliases), "group bindings")
    return aliases


def route_settings(groups=None):
    """Use generated public references for readback/Edge and the private map for installs."""
    revision = compatible_env("ROUTING_REVISION", "DIRECT_CONFIGURATION_VERSION")
    public = os.getenv("ROUTING_REFERENCES")
    legacy = os.getenv("DIRECT_DESTINATION_ALIASES")
    aliases = None
    if public:
        references = json.loads(public, object_pairs_hook=unique)
        require(isinstance(references, dict) and set(references) in (
                    {"routingRevision", "destinationAliases"},
                    {"routingRevision", "destinationAliases", "senderAccountAlias"}),
                "Unexpected routing references.")
        if "senderAccountAlias" in references:
            require(matches(r"[a-z0-9][a-z0-9._-]{0,63}", references["senderAccountAlias"]), "Invalid sender account alias.")
        require(not revision or revision == references["routingRevision"], "Mismatched routing revision.")
        revision = references["routingRevision"]
        aliases = references["destinationAliases"]
        check_aliases(aliases)
    if legacy:
        old_aliases = json.loads(legacy)
        check_aliases(old_aliases)
        require(aliases is None or aliases == old_aliases, "Mismatched destination references.")
        aliases = old_aliases
    if groups is not None:
        keys = group_aliases(groups)
        require(aliases is None or set(aliases) == set(keys), "Mismatched destination keys.")
        # Preserve existing secret-index ordering where approved references exist.
        aliases = keys if aliases is None else aliases
    check_aliases(aliases)
    return check_revision(revision), aliases


def route_sender_account():
    """Optional selected account provided by an already validated public catalog export."""
    public = os.getenv("ROUTING_REFERENCES")
    return json.loads(public, object_pairs_hook=unique).get("senderAccountAlias") if public else None


def public_references(stream):
    """Derive operator-safe references without emitting any group addresses."""
    raw = stream.read(65537)
    require(0 < len(raw) <= 65536, "input size")
    revision = compatible_env("ROUTING_REVISION", "DIRECT_CONFIGURATION_VERSION")
    names = group_aliases(json.loads(raw.decode("utf-8"), object_pairs_hook=unique))
    return {"routingRevision": check_revision(revision), "destinationAliases": names}


def check(parameters, *, mode, image, version, unbound_prod=False):
    """Bind a private parameter set to an independently checked release and intended mode."""
    require(mode in ("standby", "operator", "worker"), "mode")
    check_values(parameters, mode=mode, image=image, version=version, unbound_prod=unbound_prod)


def check_prod_pairing(parameters, *, image, version):
    """First PROD pairing is separate from ordinary TEST and standby mode inputs."""
    check_values(parameters, mode="bootstrap", image=image, version=version, unbound_prod=True)


def check_values(parameters, *, mode, image, version, unbound_prod):
    require(isinstance(parameters, dict) and parameters.keys() == FIELDS, "parameter inventory")
    require(parameters["mode"] == mode, "mode")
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
    if unbound_prod:
        require(mode in ("standby", "bootstrap") and aliases == [] and groups == {}, "unbound standby or first pairing only")
        return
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
        if sys.argv[1:] == ["routing-references"]:
            print(json.dumps(public_references(sys.stdin.buffer), separators=(",", ":")))
            sys.exit(0)
        _, mode, image, version = sys.argv
        check(read(sys.stdin.buffer), mode=mode, image=image, version=version)
    except Exception:
        sys.exit("STOP - private worker parameters rejected. Check the release and private bindings offline.")
    print("PASS - private worker parameter structure and release references match.")
