"""Private exact writable ARM 2025-07-01 versioned operator template model.

No native operation, raw diagnostic or new provider default assumption.
The dedicated operator supports only its reviewed two-container / one
AzureFile / no init-container / no scale-rule / no bound-service topology.
"""
from collections import Counter
from copy import deepcopy
import hashlib
import json
import re

from hosted_operator_policy import checked_resources, require, resource_quantity


class UnreviewedWritableTemplate(ValueError):
    """A known explicit out-of-scope versioned capability was observed."""


def shape(value, allowed, required=()):
    require(isinstance(value, dict) and set(required) <= set(value) <= set(allowed))


def text(value, *, maximum=2 * 1024 * 1024):
    require(isinstance(value, str) and len(value) <= maximum)
    return value


def optional_text(value, *, maximum=4096, empty_unset=False):
    if value is None:
        return "" if empty_unset else None
    return text(value, maximum=maximum)


def integer(value, *, minimum=0, maximum=2**63-1):
    require(type(value) is int and minimum <= value <= maximum)
    return value


def integer_default(row, key, default, *, minimum=0, maximum=2**63-1):
    value = row.get(key)
    return default if value is None else integer(value, minimum=minimum, maximum=maximum)


def optional_integer(value, *, maximum=2**63-1):
    return None if value is None else integer(value, maximum=maximum)


def array(value, *, maximum=1024):
    if value is None:
        return []
    require(isinstance(value, list) and len(value) <= maximum)
    return value


def no_entries(value):
    if array(value):
        raise UnreviewedWritableTemplate("Explicit unsupported versioned template capability.")
    return []


def string_array(value):
    return [text(item) for item in array(value, maximum=128)]


def environment(entries):
    normalized, names = [], set()
    for row in array(entries, maximum=2048):
        shape(row, ("name", "value", "secretRef"), ("name",))
        name = text(row["name"], maximum=512)
        require(bool(name) and name not in names)
        names.add(name)
        ref = row.get("secretRef")
        if ref in (None, ""):
            # The API field being optional does not prove the value of
            # an omitted plain binding in an observed template. Only an
            # explicit string (including empty) is exact model evidence.
            value = text(row.get("value"), maximum=2 * 1024 * 1024)
            normalized.append((name, "value", value))
        else:
            # The shared validated template treats a masked native value as
            # the same secret reference, never as a plain credential.
            require(isinstance(ref, str) and 0 < len(ref) <= 512 and row.get("value") in (None, "", "*******"))
            normalized.append((name, "secretRef", ref))
    # Keep actual array order rather than infer environment expansion order.
    return normalized


def mount(row):
    shape(row, ("volumeName", "mountPath", "subPath"), ("volumeName", "mountPath"))
    require(bool(text(row["volumeName"], maximum=512)) and bool(text(row["mountPath"], maximum=4096)))
    return (row["volumeName"], row["mountPath"], optional_text(row.get("subPath"), empty_unset=True))


def volume(row):
    shape(row, ("name", "storageType", "storageName", "mountOptions", "secrets"),
          ("name", "storageType", "storageName"))
    if isinstance(row["storageType"], str) and row["storageType"] != "AzureFile":
        raise UnreviewedWritableTemplate("Explicit unsupported volume storage type.")
    require(row["storageType"] == "AzureFile" and bool(text(row["name"], maximum=512))
            and bool(text(row["storageName"], maximum=512)))
    return (row["name"], row["storageType"], row["storageName"],
            optional_text(row.get("mountOptions"), empty_unset=True), no_entries(row.get("secrets")))


def header(row):
    shape(row, ("name", "value"), ("name", "value"))
    require(bool(text(row["name"], maximum=512)))
    return (row["name"], text(row["value"], maximum=4096))


def probe(row):
    shape(row, ("type", "tcpSocket", "httpGet", "failureThreshold", "initialDelaySeconds",
                "periodSeconds", "successThreshold", "timeoutSeconds", "terminationGracePeriodSeconds"), ("type",))
    kind = row["type"]
    require(kind in ("Startup", "Readiness", "Liveness"))
    tcp, http = row.get("tcpSocket"), row.get("httpGet")
    require((tcp is None) != (http is None))
    if tcp is not None:
        shape(tcp, ("port", "host"), ("port",))
        action = ("TCP", integer(tcp["port"], minimum=1, maximum=65535),
                  optional_text(tcp.get("host"), empty_unset=True))
    else:
        shape(http, ("port", "host", "path", "scheme", "httpHeaders"), ("port",))
        scheme = http.get("scheme")
        require(scheme in (None, "HTTP", "HTTPS"))
        action = (scheme or "HTTP", integer(http["port"], minimum=1, maximum=65535),
                  optional_text(http.get("host"), empty_unset=True),
                  optional_text(http.get("path")),
                  [header(item) for item in array(http.get("httpHeaders"), maximum=128)])
    success = integer_default(row, "successThreshold", 1, minimum=1, maximum=10)
    require(kind == "Readiness" or success == 1)
    # These are exact documented REST defaults. Initial delay / path are
    # deliberately NOT guessed, nor is an omitted whole probe equivalent
    # to an explicit portal-generated probe set. Keep the explicit 30/240
    # failure counts accepted in the existing native and published models.
    return (kind, action, integer_default(row, "failureThreshold", 3, minimum=1, maximum=2**31-1),
            optional_integer(row.get("initialDelaySeconds"), maximum=2**31-1),
            integer_default(row, "periodSeconds", 10, minimum=1, maximum=240),
            success, integer_default(row, "timeoutSeconds", 1, minimum=1, maximum=240),
            optional_integer(row.get("terminationGracePeriodSeconds"), maximum=3600))


def image_reference(value):
    image = text(value, maximum=1024)
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./:_-]{0,511}@sha256:[a-f0-9]{64}", image))
    return image


def container(row):
    shape(row, ("name", "image", "command", "args", "env", "resources", "probes", "volumeMounts"),
          ("name", "image", "resources"))
    require(row["name"] in ("operator", "onboarding-waha"))
    image = image_reference(row["image"])
    cpu, memory, _provider_only_ephemeral = checked_resources(row["resources"])
    probes = [probe(item) for item in array(row.get("probes"), maximum=3)]
    require(len({item[0] for item in probes}) == len(probes))
    # Probe types are independent, one per type; preserve all values.
    return (row["name"], image, string_array(row.get("command")), string_array(row.get("args")),
            environment(row.get("env")), (float(cpu), memory), sorted(probes, key=lambda item: item[0]),
            [mount(item) for item in array(row.get("volumeMounts"), maximum=16)])


def explicit_unsupported_topology(template):
    # The actual scope-verified template can prove a known unsupported
    # capability independently of unrelated malformed container properties.
    # Do not let parsing order erase that positive observation.
    if not isinstance(template, dict):
        return
    def nonempty(items):
        return isinstance(items, list) and bool(items)
    scale = template.get("scale")
    if (nonempty(template.get("initContainers")) or nonempty(template.get("serviceBinds"))
            or isinstance(scale, dict) and nonempty(scale.get("rules"))):
        raise UnreviewedWritableTemplate("Explicit unsupported versioned template capability.")
    volumes = template.get("volumes")
    if isinstance(volumes, list):
        if len(volumes) != 1:
            raise UnreviewedWritableTemplate("Explicit unsupported volume topology.")
        for row in volumes:
            if isinstance(row, dict):
                kind = row.get("storageType")
                if isinstance(kind, str) and kind and kind != "AzureFile":
                    raise UnreviewedWritableTemplate("Explicit unsupported volume storage type.")
                if nonempty(row.get("secrets")):
                    raise UnreviewedWritableTemplate("Explicit unsupported volume secret topology.")
    containers = template.get("containers")
    if isinstance(containers, list):
        if len(containers) > 2:
            raise UnreviewedWritableTemplate("Explicit unsupported container topology.")
        for row in containers:
            if (isinstance(row, dict) and isinstance(row.get("name"), str) and row["name"]
                    and row["name"] not in ("operator", "onboarding-waha")):
                raise UnreviewedWritableTemplate("Explicit unsupported container topology.")


def component_fingerprints(template, *, complete=False):
    """Private independently positive known writable field fingerprints.

    The full versioned validator remains mandatory for actual admission.
    During partial observations compare only independently parsed fields;
    do not turn an absent optional in a partial object into proof of a
    configured default. Complete captured predecessor/target maps include
    their documented normalized optional defaults for comparison.
    """
    explicit_unsupported_topology(template)
    if not isinstance(template, dict):
        return ()
    parts = {}

    def capture(key, parse):
        try:
            normalized = parse()
        except UnreviewedWritableTemplate:
            raise
        except (ValueError, KeyError, TypeError, AttributeError):
            return
        parts[key] = hashlib.sha256(json.dumps(normalized, sort_keys=True,
                                               separators=(",", ":")).encode()).hexdigest()

    def member(key, row, name, normalize):
        # Missing/null is not an independently positive value on a
        # partial sample. Only the complete typed model may normalize
        # documented default/unset representations.
        if complete or name in row and row[name] is not None:
            capture((*key, name), lambda: normalize(row.get(name)))

    def names_of(rows, field):
        require(isinstance(rows, list) and len(rows) <= 2048
                and all(isinstance(row, dict) and isinstance(row.get(field), str)
                        and bool(row[field]) for row in rows))
        names = [row[field] for row in rows]
        require(len(set(names)) == len(names))
        return names

    def distinct_rows(rows, field):
        if not isinstance(rows, list) or len(rows) > 2048:
            return []
        named = [row for row in rows if isinstance(row, dict)
                 and isinstance(row.get(field), str) and row[field]]
        counts = Counter(row[field] for row in named)
        return [row for row in named if counts[row[field]] == 1]

    def positive_text(x, maximum):
        require(bool(text(x, maximum=maximum)))
        return x

    root = ("template",)
    member(root, template, "revisionSuffix", lambda x: optional_text(x, empty_unset=True))
    member(root, template, "terminationGracePeriodSeconds", lambda x: 30 if x is None else integer(x))
    scale = template.get("scale")
    if isinstance(scale, dict):
        prefix = ("scale",)
        for key in ("minReplicas", "maxReplicas"):
            member(prefix, scale, key, integer)
        for key, default in (("cooldownPeriod", 300), ("pollingInterval", 30)):
            member(prefix, scale, key, lambda x, d=default: d if x is None else integer(x, maximum=2**31-1))

    volumes = template.get("volumes")
    if isinstance(volumes, list) and len(volumes) == 1 and isinstance(volumes[0], dict):
        row = volumes[0]
        prefix = ("volume",)
        for field in ("name", "storageName"):
            member(prefix, row, field, lambda x: positive_text(x, 512))
        member(prefix, row, "mountOptions", lambda x: optional_text(x, empty_unset=True))

    rows = template.get("containers")
    capture(("containers", "order"), lambda: names_of(rows, "name"))
    for row in distinct_rows(rows, "name"):
        name = row["name"]
        if name not in ("operator", "onboarding-waha"):
            continue
        prefix = ("container", name)
        # Image and independently parsed launch components must join the
        # SAME candidate as every other observed writable field. Separate
        # membership in two different predecessor/target models is not
        # coherent custody.
        member(prefix, row, "image", image_reference)
        for field in ("command", "args"):
            # On a partial observation absent/null is unknown, while a
            # validated explicitly empty or different list is positive.
            if complete or isinstance(row.get(field), list):
                member(prefix, row, field, string_array)

        resources = row.get("resources")
        if isinstance(resources, dict):
            def cpu(x):
                require(type(x) in (int, float) and 0 < x <= 4)
                return float(x)
            def memory(x):
                require(resource_quantity(x))
                return x
            member((*prefix, "resources"), resources, "cpu", cpu)
            member((*prefix, "resources"), resources, "memory", memory)

        env = row.get("env")
        if complete or isinstance(env, list):
            capture((*prefix, "env", "order"), lambda: names_of(array(env, maximum=2048), "name"))
        for entry in distinct_rows(env, "name"):
            # Name/order can be independently known, but a name-only row
            # or null plain value with no valid secretRef does not establish
            # a positive binding on a partial observation. In particular,
            # never invent a default or erase genuine incompleteness.
            if (complete or isinstance(entry.get("value"), str)
                    or isinstance(entry.get("secretRef"), str) and bool(entry["secretRef"])):
                capture((*prefix, "env", entry["name"], "binding"), lambda entry=entry: environment([entry])[0])

        mounts = row.get("volumeMounts")
        if complete or isinstance(mounts, list):
            capture((*prefix, "mounts", "count"), lambda: len(array(mounts, maximum=16)))
        if isinstance(mounts, list) and len(mounts) <= 16:
            for i, entry in enumerate(mounts):
                if not isinstance(entry, dict):
                    continue
                key = (*prefix, "mount", str(i))
                for field, maximum in (("volumeName", 512), ("mountPath", 4096)):
                    member(key, entry, field, lambda x, bound=maximum: positive_text(x, bound))
                member(key, entry, "subPath", lambda x: optional_text(x, empty_unset=True))

        probes = row.get("probes")
        if complete or isinstance(probes, list):
            def probe_types():
                kinds = names_of(array(probes, maximum=3), "type")
                require(set(kinds) <= {"Startup", "Readiness", "Liveness"})
                return sorted(kinds)
            capture((*prefix, "probes", "types"), probe_types)
        for entry in distinct_rows(probes, "type"):
            kind = entry["type"]
            if kind not in ("Startup", "Readiness", "Liveness"):
                continue
            key = (*prefix, "probe", kind)
            for field, default, minimum, maximum in (("failureThreshold", 3, 1, 2**31-1),
                    ("periodSeconds", 10, 1, 240), ("successThreshold", 1, 1, 10 if kind == "Readiness" else 1),
                    ("timeoutSeconds", 1, 1, 240)):
                member(key, entry, field, lambda x, d=default, lo=minimum, hi=maximum:
                       d if x is None else integer(x, minimum=lo, maximum=hi))
            member(key, entry, "initialDelaySeconds", lambda x: optional_integer(x, maximum=2**31-1))
            member(key, entry, "terminationGracePeriodSeconds", lambda x: optional_integer(x, maximum=3600))
            tcp, http = entry.get("tcpSocket"), entry.get("httpGet")
            if (tcp is None) != (http is None):
                action = tcp if tcp is not None else http
                if isinstance(action, dict):
                    capture((*key, "action"), lambda: "TCP" if tcp is not None else "HTTP")
                    member((*key, "action"), action, "port", lambda x: integer(x, minimum=1, maximum=65535))
                    member((*key, "action"), action, "host", lambda x: optional_text(x, empty_unset=True))
                    if http is not None:
                        def scheme(x):
                            require(x in (None, "HTTP", "HTTPS"))
                            return x or "HTTP"
                        member((*key, "action"), action, "scheme", scheme)
                        member((*key, "action"), action, "path", optional_text)
                        member((*key, "action"), action, "httpHeaders",
                               lambda x: [header(item) for item in array(x, maximum=128)])
    return tuple(sorted(parts.items()))


def inferred_omission_only(positive, completed, compatible):
    # A complete-map equality with a different full fingerprint cannot be
    # explained by an omitted value, even if another cohort has omissions.
    # Otherwise some compatible candidate must differ only in keys that
    # did not come from independently positive observed metadata.
    if any(completed == candidate for candidate in compatible):
        return False
    absent = object()
    for candidate in compatible:
        differences = {key for key in completed.keys() | candidate.keys()
                       if completed.get(key, absent) != candidate.get(key, absent)}
        if differences and differences.isdisjoint(positive):
            return True
    return False


def writable_template(template):
    explicit_unsupported_topology(template)
    shape(template, ("containers", "initContainers", "revisionSuffix", "scale", "serviceBinds",
                     "terminationGracePeriodSeconds", "volumes"), ("containers", "scale", "volumes"))
    containers = [container(item) for item in array(template["containers"], maximum=2)]
    require(len(containers) == 2 and {item[0] for item in containers} == {"operator", "onboarding-waha"})
    scale = template["scale"]
    shape(scale, ("minReplicas", "maxReplicas", "rules", "cooldownPeriod", "pollingInterval"),
          ("minReplicas", "maxReplicas"))
    normalized_scale = (integer(scale["minReplicas"]), integer(scale["maxReplicas"]),
                        no_entries(scale.get("rules")),
                        integer_default(scale, "cooldownPeriod", 300, maximum=2**31-1),
                        integer_default(scale, "pollingInterval", 30, maximum=2**31-1))
    # The required volume inventory itself must be returned. An omitted
    # or null inventory cannot be interpreted as an explicit empty graph.
    require(isinstance(template["volumes"], list))
    raw_volumes = array(template["volumes"], maximum=16)
    if len(raw_volumes) != 1:
        raise UnreviewedWritableTemplate("Explicit unsupported volume topology.")
    volumes = [volume(item) for item in raw_volumes]
    return (containers, no_entries(template.get("initContainers")),
            optional_text(template.get("revisionSuffix"), empty_unset=True), normalized_scale,
            no_entries(template.get("serviceBinds")),
            integer_default(template, "terminationGracePeriodSeconds", 30), volumes)


def versioned_fingerprint(template):
    return hashlib.sha256(json.dumps(writable_template(template), sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def merge_template_patch(before, patch):
    # Microsoft.App 2025-07-01 Update is JSON Merge Patch. Object fields
    # persist unless specified, arrays replace, explicit null deletes.
    if not isinstance(patch, dict):
        return deepcopy(patch)
    after = deepcopy(before) if isinstance(before, dict) else {}
    for key, value in patch.items():
        if value is None:
            after.pop(key, None)
        else:
            after[key] = merge_template_patch(after.get(key), value)
    return after
