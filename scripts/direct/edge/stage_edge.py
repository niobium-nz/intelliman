"""IM-111 (#17). Stage a stopped rootless Edge pod. Never start or remove it here."""

import argparse
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time


DAPR_SHA256 = "a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35"
WAHA = "docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf"
WAHA_ID = "1cc6e7c1937ff11eb3358d9eccfdabe25eacad4952117f16937bb21536a700a1"
COMMON = ["--pull=never", "--log-driver=none", "--http-proxy=false", "--read-only",
          "--cap-drop=ALL", "--security-opt=no-new-privileges"]

CI = Path(__file__).resolve().parents[2] / "ci"
RELEASE = CI / "direct-release.json"
PROD_RELEASE = CI / "catalog-release.json"
# New monitor releases are role-local checked-image pins. There is no
# fallback to a sender-owned or generic legacy release record.
MONITOR_RELEASES = {stage: CI / f"monitor-release-{stage.lower()}.json" for stage in ("TEST", "PROD")}
# Load from this checkout even when the operator runs Python in isolated mode.
SPEC = importlib.util.spec_from_file_location("check_worker_parameters", CI / "check_worker_parameters.py")
bindings = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bindings)


def parse_release_record(raw, fields, *, malformed):
    """Check the same exact immutable image and build identity for either role contract."""
    def unique(items):
        values = dict(items)
        if len(values) != len(items):
            raise ValueError("Duplicate release field.")
        return values

    record = json.loads(raw, object_pairs_hook=unique)
    if (not isinstance(record, dict) or set(record) != fields
            or not all(type(record[k]) is int and 1 <= record[k] < 10**15 for k in ("run", "attempt"))
            or not all(isinstance(record[k], str) for k in ("source", "image", "image_id"))
            or not re.fullmatch("[0-9a-f]{40}", record["source"])
            or not re.fullmatch(r"docker\.io/niobiumnz/intelliman@sha256:[0-9a-f]{64}", record["image"])
            or not re.fullmatch("sha256:[0-9a-f]{64}", record["image_id"])):
        raise ValueError(malformed)
    return record


def release_record(path, fields, *, missing, malformed):
    if path.is_symlink() or not path.is_file():
        raise ValueError(missing)
    return parse_release_record(path.read_bytes(), fields, malformed=malformed)


RELEASE_FIELDS = {"source", "run", "attempt", "image", "image_id"}
MAX_MONITOR_RELEASE_BYTES = 65536


def release(environment="TEST", *, catalog=False):
    """Select the exact historical release. Never fall back to legacy TEST."""
    if environment not in ("TEST", "PROD"):
        raise ValueError("Invalid release environment.")
    path = PROD_RELEASE if environment == "PROD" or catalog else RELEASE
    record = release_record(path, RELEASE_FIELDS, missing=f"Expected the published {environment} release record.",
                            malformed="Invalid Direct release record.")
    return record["image"], record["image_id"].removeprefix("sha256:")


def parse_monitor_release_record(raw, environment):
    """Validate the selected role/environment/contract from the exact supplied bytes."""
    if environment not in MONITOR_RELEASES:
        raise ValueError("Invalid monitor environment.")
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_MONITOR_RELEASE_BYTES:
        raise ValueError("Invalid independent monitor release record.")
    record = parse_release_record(raw, RELEASE_FIELDS | {"role", "environment", "queueContract"},
                                  malformed="Invalid independent monitor release record.")
    if (record["role"] != "monitor" or record["environment"] != environment
            or record["queueContract"] != INDEPENDENT_CONTRACT):
        raise ValueError("Use only the selected independently reviewed monitor release.")
    return record


def monitor_release_record(environment, *, expected_sha256=None):
    """Read only bounded selected monitor bytes, optionally binding a verified fixture digest."""
    if environment not in MONITOR_RELEASES:
        raise ValueError("Invalid monitor environment.")
    path = MONITOR_RELEASES[environment]
    def epoch(value):
        return (value.st_dev, value.st_ino, value.st_mode, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
    try:
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            parent_before = os.fstat(parent)
            with os.fdopen(os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent), "rb") as stream:
                before = os.fstat(stream.fileno())
                if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_MONITOR_RELEASE_BYTES:
                    raise ValueError("Invalid independent monitor release record.")
                raw = stream.read(MAX_MONITOR_RELEASE_BYTES + 1)
                after = os.fstat(stream.fileno())
                named = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
                parent_after = os.fstat(parent)
                parent_named = path.parent.stat(follow_symlinks=False)
                if (epoch(before) != epoch(after) or epoch(before) != epoch(named)
                        or epoch(parent_before) != epoch(parent_after) or epoch(parent_before) != epoch(parent_named)
                        or len(raw) != before.st_size):
                    raise ValueError("Independent monitor release record changed during read.")
        finally:
            os.close(parent)
    except OSError as exc:
        raise ValueError(f"Expected the independently qualified {environment} monitor release record.") from exc
    if expected_sha256 is not None and (
            not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256)
            or hashlib.sha256(raw).hexdigest() != expected_sha256):
        raise ValueError("Independent monitor release record differs from the selected fixture identity.")
    return parse_monitor_release_record(raw, environment)


def select_monitor_release(environment, image, *, expected_sha256=None):
    """Admit only a separately reviewed immutable monitor release for this stage."""
    record = monitor_release_record(environment, expected_sha256=expected_sha256)
    if record["image"] != image:
        raise ValueError("Use only the selected independently reviewed monitor release.")
    return record["image"], record["image_id"].removeprefix("sha256:")


def select_release(environment, image):
    approved, image_id = release(environment)
    if environment == "TEST" and image != approved and (PROD_RELEASE.exists() or PROD_RELEASE.is_symlink()):
        # The new immutable release can be verified on TEST before PROD; the old installed/test baseline remains intact.
        approved, image_id = release("TEST", catalog=True)
    if image != approved:
        raise ValueError("Use the reviewed Server release digest.")
    return approved, image_id


_NATIVE_MONITOR_CONTEXT = ContextVar("independent_monitor_native_context", default=None)


def podman(*args):
    selected_context = _NATIVE_MONITOR_CONTEXT.get()
    if selected_context is not None:
        return selected_context.invoke(args)
    result = subprocess.run(["podman", "--remote=false", *args], check=True,
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
    return result.stdout.strip()


def checked_binary(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing standalone daprd binary.")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != DAPR_SHA256 or path.stat().st_mode & 0o005 != 0o005:
        raise ValueError("Expected executable Linux amd64 daprd 1.19.3 stablecomponents.")
    return path.resolve()


TOKEN_DIR = "/run/intelliman-identity"
TOKEN_PATH = TOKEN_DIR + "/token"
PAGE_CREDENTIALS = {
    "ScrapeCreatorsPublic": ("pages-key", "SCRAPECREATORS_API_KEY"),
    "LurkApiPublic": ("lurk-pages-key", "LURKAPI_API_KEY"),
}
READER_TRIAL_MAX_SECONDS = 30 * 60
READER_TRIAL_ASSERTION_MAX_AGE = 4 * 60


def identity_dir(pod, purpose):
    # Bind a directory, not a single inode. The issuer can rotate its file by rename.
    selected_context = _NATIVE_MONITOR_CONTEXT.get()
    root = (selected_context.identity_root if selected_context is not None else
            Path(os.environ.get("INTELLIMAN_EDGE_IDENTITY_ROOT", os.environ.get("XDG_RUNTIME_DIR", ""))))
    return root / pod / purpose


def identity_directories(pod):
    paths = [identity_dir(pod, purpose) for purpose in ("storage", "bus")]
    parent = paths[0].parent
    if (not parent.is_absolute() or ":" in str(parent) or parent.resolve(strict=True) != parent
            or parent.stat().st_uid != os.getuid() or stat.S_IMODE(parent.stat().st_mode) != 0o700):
        raise ValueError("Expected a private environment identity directory.")
    for directory in paths:
        meta = directory.lstat()
        if (not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.getuid()
                or stat.S_IMODE(meta.st_mode) not in (0o711, 0o755)):
            raise ValueError("Expected dedicated identity directories.")
    if paths[0].samefile(paths[1]):
        raise ValueError("Each workload needs a separate token file.")
    return paths


def check_identities(pod):
    paths = identity_directories(pod)
    tokens = []
    identities = set()
    for directory in paths:
        token = directory / "token"
        if list(directory.iterdir()) != [token]:
            raise ValueError("Expected one dedicated identity directory per workload.")
        item = token.lstat()
        if not stat.S_ISREG(item.st_mode) or item.st_nlink != 1 or not item.st_size:
            raise ValueError("Missing or unsafe workload token file.")
        tokens.append(str(token))
        identities.add((item.st_dev, item.st_ino))
    # Separate directories can still expose the same file through bind mounts.
    if len(identities) != len(paths):
        raise ValueError("Each workload needs a separate token file.")
    owners = podman("unshare", "stat", "-c", "%u:%a", *tokens).splitlines()
    if owners != ["1654:400", "1654:400"]:
        raise ValueError("Expected read-only files owned by the mapped application UID.")


def check_reader_trial_assertions(pod, *, at=None):
    """A missing renewal must stop an operator-owned TEST posting window."""
    if pod != "intelliman-edge-test":
        raise ValueError("The assertion freshness check belongs to the TEST reader trial.")
    now = time.time() if at is None else at
    for directory in identity_directories(pod):
        token = directory / "token"
        item = token.lstat()
        if (not stat.S_ISREG(item.st_mode) or item.st_nlink != 1 or not item.st_size
                or stat.S_IMODE(item.st_mode) != 0o400
                or not 0 <= now - item.st_mtime < READER_TRIAL_ASSERTION_MAX_AGE):
            raise ValueError("Missing or stale TEST workload assertion. Pause the reader.")


class RouteCheckError(ValueError):
    pass


class ComponentCheckError(ValueError):
    pass


def checked_queue_component(path):
    if not path.is_file() or path.is_symlink() or ":" in str(path):
        raise ComponentCheckError("Expected the checked local Dapr queue component file.")
    if not path.stat().st_mode & stat.S_IROTH:
        raise ComponentCheckError(
            "The Dapr user cannot read the checked non-secret queue component. "
            "Set only that queue YAML to mode 0444 or 0644, then stage again.")
    return path


def configuration_object(items):
    # The .NET provider flattens keys with ":" and compares paths without regard to case.
    folded = {}
    for key, value in items:
        if not key.isascii() or ":" in key or key.lower() in folded:
            raise ValueError("Ambiguous configuration path.")
        folded[key.lower()] = value
    return folded


def route_destinations(route, sender_account=None, *, preprocessing=False):
    if "nexthop" not in route:
        if "preprocess" in route:
            raise ValueError("A Destination route cannot select a rewrite profile.")
        targets = route["destinations"]
    else:
        hop = route["nexthop"]
        if "destinations" in route or not isinstance(hop, dict):
            raise ValueError("Expected one implemented next hop.")
        if hop.get("kind") == "Queue":
            rewrite = route.get("preprocess")
            if (not preprocessing or set(hop) != {"kind", "queue"}
                    or hop["queue"] != "preprocesspostcommand" or not isinstance(rewrite, dict)
                    or set(rewrite) != {"profileid", "profileversion", "destinations"}
                    or not all(bindings.matches(r"[0-9A-Za-z_.-]{1,128}", rewrite[key])
                               for key in ("profileid", "profileversion"))):
                raise ValueError("The Queue route requires the enabled TEST preprocessing contract.")
            targets = rewrite["destinations"]
        elif set(hop) == {"kind", "destinations"} and hop["kind"] == "Destination" and "preprocess" not in route:
            targets = hop["destinations"]
        else:
            raise ValueError("Expected an implemented destination next hop.")
    if not isinstance(targets, list):
        raise ValueError("Expected destination list.")
    scoped = [isinstance(target, dict) for target in targets]
    if any(scoped) and ("nexthop" not in route or not all(scoped)):
        raise ValueError("Use one consistent destination reference shape.")
    result = []
    for target in targets:
        if isinstance(target, dict):
            if set(target) != {"accountalias", "groupalias"} or sender_account is None or target["accountalias"] != sender_account:
                raise ValueError("Destination account is not the selected sender.")
            result.append(target["groupalias"])
        else:
            result.append(target)
    return result


def source_features(root, pod, pages, reader, reader_trial):
    """Read the same canonical Relay switches consumed by the Server, not another alias list."""
    relay = root.get("relay", {})
    if not isinstance(relay, dict):
        raise ValueError("Expected Relay configuration.")
    features = {}
    for name in ("publicationoutbox", "preprocesssource", "historyrecovery"):
        section = relay.get(name, {})
        if not isinstance(section, dict) or type(section.get("enabled", False)) is not bool:
            raise ValueError("Source feature Enabled must be a JSON boolean.")
        features[name] = section.get("enabled", False)
    whatsapp_history = relay.get("historyrecovery", {}).get("whatsappenabled", False)
    if type(whatsapp_history) is not bool:
        raise ValueError("WhatsApp history recovery must be a JSON boolean.")
    features["whatsapphistory"] = whatsapp_history
    if relay.get("historyrecovery", {}).get("targetenabled", False) is not False:
        raise ValueError("Sender target history is not an Edge capability.")
    if any(features.values()) and pod != "intelliman-edge-test":
        raise ValueError("The durable source candidate is TEST only; the PROD release remains Direct.")
    if any(features.values()) and relay.get("enabled", True) is not True:
        raise ValueError("Durable source features require Relay:Enabled.")
    if features["preprocesssource"] and not features["publicationoutbox"]:
        raise ValueError("Preprocessing requires the durable publication outbox.")
    if features["historyrecovery"] and (not features["publicationoutbox"] or not pages):
        raise ValueError("Explicit history recovery requires a normal durable Page source.")
    if features["whatsapphistory"] and (not features["publicationoutbox"] or not reader or reader_trial):
        raise ValueError("WhatsApp history requires the normal durable TEST reader, not the bounded rehearsal.")
    return features


def checked_whatsapp_history(private_settings):
    """Mirror the actual ReaderSources/WhatsAppHistoryRegistration selection.

    Preserve logical source keys exactly (the product compares them ordinally),
    while reading configuration property names case-insensitively. The earlier
    recursive settings parse already rejects ambiguous configuration paths.
    """
    def section(value):
        if not isinstance(value, dict):
            raise ValueError("Expected history configuration section.")
        return configuration_object(value.items())

    def alias(value):
        if not bindings.matches(r"[0-9A-Za-z_.-]{1,128}", value):
            raise ValueError("Expected configured reader identity.")
        return value

    root = section(section(private_settings)["intelliman"])
    watcher = section(section(root["watchers"])["whatsapp"])
    source_records = watcher["sources"]
    routes = section(root["routes"])["whatsapp"]
    if not isinstance(source_records, dict) or not isinstance(routes, dict):
        raise ValueError("Expected existing WhatsApp sources and routes.")
    expected = [alias(section(route)["sourceid"]) for route in routes.values()]
    if not expected or len(expected) != len(set(expected)) or set(expected) != set(source_records):
        raise ValueError("Expected one routed WhatsApp group per source.")
    legacy = watcher.get("accountalias")
    accounts = {}
    for source_id, record in source_records.items():
        source = section(record)
        account = alias(source["accountalias"] if source.get("accountalias") is not None else legacy)
        group = source.get("groupid")
        if not bindings.matches(r"[0-9]{1,32}(-[0-9]{1,32})?@g\.us", group):
            raise ValueError("Expected existing WhatsApp source group.")
        selected_groups = accounts.setdefault(account, {})
        if group in selected_groups:
            raise ValueError("Duplicate reader group within one account.")
        selected_groups[group] = source
    runtime = section(watcher.get("runtime", {}))
    selected = runtime.get("accountalias")
    if selected is None:
        selected = legacy
    if selected is None and len(accounts) == 1:
        selected = next(iter(accounts))
    if not isinstance(selected, str) or selected not in accounts:
        raise ValueError("History requires the exact configured reader runtime account.")
    if not bindings.matches(r"[a-f0-9]{64}", runtime.get("accountfingerprint")):
        raise ValueError("History requires the existing private reader fingerprint.")
    selected_history = 0
    # Only the current owning account's history entries reach the actual
    # registration. Other source accounts remain in the canonical config,
    # but cannot make history eligible for this reader or supply its boundary.
    for source in accounts[selected].values():
        history = section(source.get("historyrecovery", {}))
        enabled = history.get("enabled", False)
        if type(enabled) is not bool:
            raise ValueError("HistoryRecovery:Enabled must be an explicit JSON boolean.")
        if not enabled:
            continue
        start = source.get("watchstartutc")
        # Deliberate UTC boundary, matching the product's nondefault UTC
        # DateTimeOffset. No wall-clock rule or new future-window policy.
        if not bindings.matches(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,7})?(?:Z|\+00:00)", start):
            raise ValueError("Expected explicit history WatchStartUtc.")
        instant = datetime.fromisoformat(start.replace("Z", "+00:00"))
        if instant == datetime.min.replace(tzinfo=timezone.utc):
            raise ValueError("History WatchStartUtc must not be the default timestamp.")
        selected_history += 1
    if not selected_history:
        raise ValueError("No explicitly enabled history source belongs to this reader.")


INDEPENDENT_CONTRACT = "SourcePublicationV3"
INDEPENDENT_IMAGE_LABEL = '{{index .Config.Labels "nz.co.niobium.intelliman.independent-source-publication"}}'


def independent_monitor_sources(raw, pages, reader):
    """Check only the selected monitor sources; never open sender references.

    The previous recursive parse already refused ambiguous .NET paths. Here
    retain the original spelling of logical source identifiers, as the runtime
    does, while reading configuration property names case-insensitively.
    """
    def section(value):
        if not isinstance(value, dict):
            raise ValueError("Expected monitor configuration object.")
        return configuration_object(value.items())

    def logical(value):
        if not bindings.matches(r"[0-9A-Za-z_.-]{1,128}", value):
            raise ValueError("Expected monitor source identity.")
        return value

    root = section(section(raw)["intelliman"])
    forbidden = {"routes", "routingrevision", "configurationversion", "senderroutingrevision",
                 "senderroutes", "legacydispatch", "destinations", "whatsapp", "dispatch"}
    if set(root) & forbidden or set(section(root.get("dapr", {}))) & {
            "publisherappid", "publishercomponent", "recoverypublisherappid",
            "preprocessorpublisherappid", "preprocessorpublishercomponent"}:
        raise ValueError("Monitor settings must not contain sender settings.")
    relay = section(root.get("relay", {}))
    for name in ("publicationrecovery", "preprocessordispatch", "recoverycontrol", "durabledispatch"):
        if section(relay.get(name, {})).get("enabled", False) is not False:
            raise ValueError("Legacy durable capability is not available for the independent monitor.")
    if section(section(relay.get("durabledispatch", {})).get("repairexecution", {})).get("enabled", False) is not False:
        raise ValueError("Legacy repair capability is not available for the independent monitor.")
    watchers = section(root.get("watchers", {}))
    for kind, enabled in (("facebookpage", pages), ("whatsapp", reader)):
        if not enabled:
            continue
        watcher = section(watchers[kind])
        sources = watcher.get("sources")
        if not isinstance(sources, dict) or not sources:
            raise ValueError("Configure the selected monitor sources.")
        accounts = {}  # independently owned reader accounts only
        page_ids = set()
        for source_id, record in sources.items():
            logical(source_id)
            source = section(record)
            if kind == "facebookpage":
                # The existing product also checks Page-specific polling
                # intervals and supported provider at composition.
                if set(source) - {"pageid", "url", "watchstartutc", "startutc", "intervalseconds"}:
                    raise ValueError("Expected only Page source settings.")
                page_id = source.get("pageid")
                if not bindings.matches(r"[0-9]{1,32}", page_id) or page_id in page_ids:
                    raise ValueError("Expected a unique Page identity.")
                page_ids.add(page_id)
                url = source.get("url")
                if url is not None and not bindings.matches(r"https://www\.facebook\.com/[A-Za-z0-9._-]{1,128}/?", url):
                    raise ValueError("Invalid Page URL.")
                start = source.get("watchstartutc", source.get("startutc"))
                if ("watchstartutc" in source and "startutc" in source and source["watchstartutc"] != source["startutc"]
                        or not bindings.matches(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", start)
                        or datetime.fromisoformat(start.replace("Z", "+00:00")) == datetime.min.replace(tzinfo=timezone.utc)):
                    raise ValueError("Expected explicit Page watch start.")
            else:
                if set(source) - {"accountalias", "groupid", "watchstartutc"}:
                    raise ValueError("Expected only WhatsApp reader source settings.")
                account = logical(source.get("accountalias", watcher.get("accountalias")))
                group = source.get("groupid")
                if not bindings.matches(r"[0-9]{1,32}(-[0-9]{1,32})?@g\.us", group):
                    raise ValueError("Expected an owned reader group.")
                groups = accounts.setdefault(account, set())
                if group in groups:
                    raise ValueError("Duplicate group for reader account.")
                groups.add(group)
        if kind == "facebookpage" and watcher.get("backend") not in PAGE_CREDENTIALS:
            raise ValueError("Select the supported Page backend.")
        if kind == "whatsapp":
            selected = section(watcher.get("runtime", {})).get("accountalias", watcher.get("accountalias"))
            if selected is None and len(accounts) == 1:
                selected = next(iter(accounts))
            if selected not in accounts:
                raise ValueError("Select the owning reader account.")


@dataclass(frozen=True, slots=True)
class _UnqualifiedMonitorLogicalRoster:
    _logical: tuple[tuple[str, str], ...] = field(repr=False)

    def private_roster(self): return self._logical

    @property
    def actual_provenance_verified(self): return False

    @property
    def actual_currentness_verified(self): return False

    @property
    def actual_custody_verified(self): return False

    @property
    def actual_approval_verified(self): return False

    @property
    def actual_provider_membership_verified(self): return False

    @property
    def authority_verified(self): return False


def project_independent_test_source_roster(raw, *, environment, profile, selected_reader_account):
    """Pure supplied-byte TEST both-source logical roster, no actual read.

    A future separately qualified owning monitor custodian supplies the
    already allowed original bytes and independently selected role/profile
    and reader account. Never invoke Podman, keep a physical source/account
    value, consult sender settings or emit this private candidate publicly.
    The existing native stopped-stage path is not called or modified here.
    """
    try:
        return _project_independent_test_source_roster(raw,environment,profile,selected_reader_account)
    except Exception:
        pass
    del raw,selected_reader_account
    raise ValueError("Independent TEST monitor logical source roster is unconfirmed.") from None


def _project_independent_test_source_roster(raw,environment,profile,selected_reader_account):
    if (type(raw) is not bytes or not 0 < len(raw) <= 65536 or type(environment) is not str or environment != "TEST" or type(profile) is not str or profile != "both"
            or type(selected_reader_account) is not str or not bindings.matches(r"[0-9A-Za-z_.-]{1,128}",selected_reader_account)):
        raise ValueError("scope")
    def finite(value):
        result=float(value)
        if not math.isfinite(result):raise ValueError("number")
        return result
    def constant(_):raise ValueError("constant")
    def section(value):
        if type(value) is not dict:raise ValueError("object")
        return configuration_object(value.items())
    # Exact original duplicate-key parser for logical key spelling, and
    # the same recursive folded path guard as the ordinary monitor stage.
    text=raw.decode("utf-8")
    folded=json.loads(text,object_pairs_hook=configuration_object,parse_float=finite,parse_constant=constant)
    original=json.loads(text,object_pairs_hook=bindings.unique,parse_float=finite,parse_constant=constant)
    if set(section(folded))!={"intelliman"}:raise ValueError("root")
    root=folded["intelliman"];relay=root["relay"]
    # Native stage independently chooses exact TEST/Edge/both using
    # explicit environment bindings. Reject contradictory supplied
    # declarations, never infer actual deployed role from this body.
    if (root.get("environment","TEST")!="TEST" or root.get("role","Edge")!="Edge"
            or relay.get("queuecontract")!=INDEPENDENT_CONTRACT or relay.get("enabled",True) is not True
            or any(source_features(root,"intelliman-edge-test",True,True,False).values())):
        raise ValueError("role")
    watches=section(section(section(original)["intelliman"])["watchers"])
    page=section(watches["facebookpage"]);reader=section(watches["whatsapp"])
    for watcher,child in ((page,"polling"),(reader,"capture")):
        if watcher.get("enabled",True) is not True or section(watcher.get(child,{})).get("enabled",True) is not True:
            raise ValueError("profile")
    trial=page.get("trialenabled",False)
    if "trialpostid" in page or not (trial is False or type(trial) is str and trial.strip().lower()=="false"):
        raise ValueError("trial")
    independent_monitor_sources(original,True,True)
    def singleton(watcher):
        rows=watcher["sources"]
        if type(rows) is not dict or len(rows)!=1:raise ValueError("selection")
        key,record=next(iter(rows.items()))
        # Existing .NET/source grammar plus no nested environment key
        # ambiguity when the chosen logical key is later mapped privately.
        if not bindings.matches(r"[0-9A-Za-z_.-]{1,128}",key) or "__" in key or key.endswith("_"):
            raise ValueError("logical identity")
        return key,section(record)
    page_key,_=singleton(page);reader_key,source=singleton(reader)
    account=source.get("accountalias",reader.get("accountalias"))
    selected=section(reader.get("runtime",{})).get("accountalias",reader.get("accountalias"))
    if selected is None:selected=account  # one exact independently owned reader source only
    if account!=selected_reader_account or selected!=selected_reader_account:raise ValueError("reader selection")
    return _UnqualifiedMonitorLogicalRoster((("FacebookPage",page_key),("WhatsApp",reader_key)))


def checked_settings(pod, pages, reader, reader_trial=False, *, queue_contract=None):
    """Inspect only the selected local settings; legacy retains its old reference check."""
    independent = queue_contract == INDEPENDENT_CONTRACT
    try:
        if queue_contract is not None and not independent:
            raise ValueError("Unknown monitor queue contract.")
        name = pod + "-settings"
        raw = podman("secret", "inspect", "--showsecret", name)
        report, = json.loads(raw, object_pairs_hook=bindings.unique)
        settings_id = report["ID"]
        if report["Spec"]["Name"] != name or not bindings.matches("[a-z0-9]{25}", settings_id):
            raise ValueError("Unexpected settings identity.")
        root = json.loads(report["SecretData"], object_pairs_hook=configuration_object)["intelliman"]
        relay = root.get("relay", {})
        if not isinstance(relay, dict):
            raise ValueError("Expected Relay configuration.")
        # Do not infer role/release policy from a private settings payload.
        # The caller selected a release before secret inspection, and the
        # settings must agree. A v3 payload never enters the legacy route check.
        if independent != ("queuecontract" in relay):
            raise ValueError("Monitor queue contract and selected release mode disagree.")
        features = source_features(root, pod, pages, reader, reader_trial)
        if independent:
            if (relay["queuecontract"] != INDEPENDENT_CONTRACT or relay.get("enabled", True) is not True
                    or any(features.values()) or reader_trial):
                raise ValueError("Expected independent normal monitor capability.")
            independent_monitor_sources(json.loads(report["SecretData"], object_pairs_hook=bindings.unique), pages, reader)
            features["independent"] = True
        else:
            # Historical v1/v2 staging remains separate. Only it consults
            # prior shared route references; never use them in neutral mode.
            version, aliases = bindings.route_settings()
            sender_account = bindings.route_sender_account()
            configured = root.get("routingrevision", root.get("configurationversion"))
            if configured != version or ("configurationversion" in root and root["configurationversion"] != version):
                raise ValueError("Incorrect route version.")
        if features["whatsapphistory"]:
            # The .NET source keys retain their original spelling; the
            # ordinary staging parser folded it only for property lookups.
            checked_whatsapp_history(json.loads(report["SecretData"], object_pairs_hook=bindings.unique))
        preprocessing = features["preprocesssource"]
        page_credential = None
        if pages:
            settings = root.get("watchers", {}).get("facebookpage", {})
            page_credential = PAGE_CREDENTIALS[settings.get("backend", "ScrapeCreatorsPublic")]
            # Never turn a previously bounded one-post scope into an ordinary
            # continuous watch, including when staging an older normal image.
            prior_trial = settings.get("trialenabled", False)
            explicit_off = prior_trial is False or (isinstance(prior_trial, str) and prior_trial.strip().lower() == "false")
            if "trialpostid" in settings or not explicit_off:
                raise ValueError("Historical Page trial settings are not supported by the current product.")
        if independent:
            return settings_id, page_credential, None, features
        allowed = set(aliases)
        for kind, enabled in (("facebookpage", pages), ("whatsapp", reader)):
            if not enabled:
                continue
            routes = root["routes"][kind]
            if not isinstance(routes, dict) or not routes:
                raise ValueError("Missing enabled routes.")
            for route in routes.values():
                targets = route_destinations(route, sender_account, preprocessing=preprocessing)
                bindings.check_aliases(targets)
                if not allowed.issuperset(targets):
                    raise ValueError("Unknown destination.")
        # A name can be rebound while other containers are being created.
        if reader_trial:
            sources = root["watchers"]["whatsapp"]["sources"]
            routes = root["routes"]["whatsapp"]
            if (not isinstance(sources, dict) or len(sources) != 1 or len(routes) != 1):
                raise ValueError("Expected one WhatsApp test source and route.")
            alias, group = next(iter(sources.items()))
            route = next(iter(routes.values()))
            if route["sourceid"] != alias or len(route_destinations(route, sender_account, preprocessing=preprocessing)) != 1:
                raise ValueError("The TEST WhatsApp scope must match its only route.")
            return settings_id, page_credential, checked_reader_trial(pod, group["groupid"]), features
        return settings_id, page_credential, None, features
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OSError, subprocess.SubprocessError):
        if independent:
            raise RouteCheckError("Monitor source check failed. Verify only its private source settings.") from None
        raise RouteCheckError("Edge route check failed. Verify the settings and Dispatcher references privately.") from None


def checked_reader_trial(pod, group_id):
    name = pod + "-reader-trial"
    report, = json.loads(podman("secret", "inspect", "--showsecret", name),
                         object_pairs_hook=bindings.unique)
    secret_id = report["ID"]
    raw = report["SecretData"]
    if (report["Spec"]["Name"] != name or not bindings.matches("[a-z0-9]{25}", secret_id)
            or not isinstance(raw, str) or len(raw) > 512):
        raise ValueError("Expected the private TEST reader trial binding.")
    values = json.loads(raw, object_pairs_hook=bindings.unique)
    now = int(time.time())
    if (not isinstance(values, dict) or set(values) != {"group", "challenge", "since", "expires"}
            or values["group"] != group_id or not bindings.matches(r"[0-9]{1,32}(-[0-9]{1,32})?@g\.us", group_id)
            or not bindings.matches("[a-f0-9]{12}", values["challenge"])
            or type(values["since"]) is not int or type(values["expires"]) is not int
            or not now <= values["since"] <= now + 60 or not 15 <= values["expires"] - values["since"] <= READER_TRIAL_MAX_SECONDS):
        raise ValueError("Expected one matching bounded TEST reader trial.")
    return secret_id


def reader_trial_files():
    base = Path(__file__).resolve().parent
    scripts = (
        (base / "reader-trial-gate.cjs", "/opt/intelliman/scripts/direct/edge/reader-trial-gate.cjs"),
        (base.parents[1] / "poc" / "whatsapp-reader.cjs", "/opt/intelliman/scripts/poc/whatsapp-reader.cjs"),
    )
    mounts = []
    for path, target in scripts:
        if not path.is_file() or path.is_symlink() or ":" in str(path) or not path.stat().st_mode & stat.S_IROTH:
            raise ValueError("The private TEST runner needs the checked, readable trial script.")
        mounts.extend(["--volume", f"{path}:{target}:ro"])
    return mounts


def check_local_image(image, image_id, trial=False, lurk=False):
    if podman("info", "--format", "{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}}") != "true linux amd64":
        raise ValueError("Use a local rootless Linux amd64 Podman engine.")
    details = podman("image", "inspect", "--format", "{{.Id}} {{.Os}} {{.Architecture}}", image)
    if details.removeprefix("sha256:") != image_id + " linux amd64":
        raise ValueError("Local image differs from the reviewed Linux amd64 release.")
    if trial and podman("image", "inspect", "--format",
                        '{{index .Config.Labels "nz.co.niobium.intelliman.page-trial"}}', image) != "1":
        raise ValueError("The reviewed image does not implement bounded Page trials.")
    if lurk:
        check_page_provider_image(image)


def check_page_provider_image(image):
    if podman("image", "inspect", "--format",
                       '{{index .Config.Labels "nz.co.niobium.intelliman.page-provider-selection"}}', image) != "1":
        raise ValueError("The reviewed image does not implement Facebook provider selection.")


def secret(pod, name, target):
    return "--secret=" + pod + "-" + name + ",type=env,target=" + target


def azure(pod, purpose):
    return [secret(pod, purpose + "-tenant", "AZURE_TENANT_ID"),
            secret(pod, purpose + "-client", "AZURE_CLIENT_ID"),
            "--volume", f"{identity_dir(pod, purpose)}:{TOKEN_DIR}:ro",
            "-e", "AZURE_AUTHORITY_HOST=https://login.microsoftonline.com/",
            "-e", "AZURE_FEDERATED_TOKEN_FILE=" + TOKEN_PATH]


def stage(environment, profile, image, daprd, *, offline=False, queue_contract=None, expected_monitor_release_sha256=None):
    selected_context = _NATIVE_MONITOR_CONTEXT.get()
    if selected_context is not None:
        selected = selected_context.package.summary
        if (environment != "TEST" or profile != selected_context.profile or offline
                or profile not in ("pages","reader","both") or queue_contract != INDEPENDENT_CONTRACT
                or image != selected["monitorRecord"]["image"]
                or expected_monitor_release_sha256 != selected["monitorRecordSha256"]):
            raise ValueError("Expected exact registered independent TEST stage.")
    if profile == "pages-trial":
        raise ValueError("Historical Page trial profile is retired; current product staging is continuous and never substitutes for a bounded trial.")
    reader_trial = profile == "reader-trial"
    if (offline or reader_trial) and environment != "TEST":
        raise ValueError("Offline rehearsals and trial profiles require TEST.")
    if environment not in ("TEST", "PROD") or profile not in ("pages", "reader", "reader-trial", "both"):
        raise ValueError("Choose one environment and watcher profile.")
    if queue_contract not in (None, INDEPENDENT_CONTRACT):
        raise ValueError("Unknown selected queue contract.")
    independent = queue_contract == INDEPENDENT_CONTRACT
    if not independent and expected_monitor_release_sha256 is not None:
        raise ValueError("Historical staging cannot adopt an independent monitor release identity.")
    approved, server_id = (select_monitor_release(environment, image, expected_sha256=expected_monitor_release_sha256) if independent
                           else select_release(environment, image))
    suffix = environment.lower()
    pod = "intelliman-edge-" + suffix
    binary = (selected_context.checked_daprd_path(daprd, DAPR_SHA256) if selected_context is not None
              else checked_binary(daprd))
    if ":" in str(binary):
        raise ValueError("Invalid daprd mount path.")
    component = checked_queue_component(Path(__file__).resolve().parent / suffix / "queues.yaml")
    check_local_image(image, server_id)
    if independent and podman("image", "inspect", "--format", INDEPENDENT_IMAGE_LABEL, image) != "3":
        raise ValueError("The reviewed monitor image does not implement independent queue publications.")
    pages = profile in ("pages", "both")
    reader = profile in ("reader", "reader-trial", "both")
    volume = pod + "-reader-auth"
    check_identities(pod)
    names = ["settings", "storage-tenant", "storage-client", "bus-tenant", "bus-client"]
    settings_id, page_credential, reader_trial_id, features = checked_settings(pod, pages, reader, reader_trial,
                                                                                queue_contract=queue_contract)
    if features.get("independent", False) != independent:
        raise ValueError("Monitor settings did not match the selected release mode.")
    if any(value for name, value in features.items() if name != "independent"):
        if podman("image", "inspect", "--format",
                  '{{index .Config.Labels "nz.co.niobium.intelliman.durable-source"}}', image) != "1":
            raise ValueError("The reviewed image does not implement the durable source features.")
        if features["preprocesssource"]:
            component = checked_queue_component(Path(__file__).resolve().parent / "test" / "queues-preprocess.yaml")
        if features["whatsapphistory"] and podman("image", "inspect", "--format",
                '{{index .Config.Labels "nz.co.niobium.intelliman.whatsapp-retained-history"}}', image) != "1":
            raise ValueError("The reviewed image does not implement typed WhatsApp retained history.")
    if page_credential == PAGE_CREDENTIALS["LurkApiPublic"]:
        check_page_provider_image(image)
    if page_credential:
        names.append(page_credential[0])
    if reader:
        names.extend(["reader-key", "reader-key-hash", "reader-hook", "reader-operator"])
        podman("volume", "exists", volume)
        podman("image", "exists", WAHA)
    for name in names:
        podman("secret", "exists", pod + "-" + name)
    if reader_trial:
        trial_mounts = reader_trial_files()

    if selected_context is not None:
        selected_context.prepare_stopped_effects(binary, component, settings_id, page_credential)
        selected_context.execute_stopped_effects()
    else:
        # Do not replace a pod or clean up after an uncertain write. The operator can
        # inspect the stopped pod and reconcile it without losing reader credentials.
        network = "none" if offline else "pasta:-t,none,-u,none,-T,none,-U,none"
        podman("pod", "create", "--name", pod, "--share=net", "--network=" + network)
        create = ["create", "--pod", pod, *COMMON]
        # With no external interface, Dapr cannot select an outbound host address.
        host = ["-e", "DAPR_HOST_IP=127.0.0.1"] if offline else []
        podman(*create, "--name", pod + "-dapr", "--user=1654:1654", *host,
               "--volume", f"{binary}:/opt/daprd:ro",
               "--volume", f"{component}:/opt/components/queues.yaml:ro",
               *azure(pod, "bus"), "--entrypoint=/opt/daprd", image,
               "--app-id", pod, "--dapr-listen-addresses", "127.0.0.1",
               "--resources-path", "/opt/components", "--enable-metrics=false")

        watcher = []
        if page_credential:
            watcher.append(secret(pod, *page_credential))
        if reader_trial:
            podman(*create, "--name", pod + "-reader-gate", "--user=1654:1654", *trial_mounts,
                   "--secret=" + reader_trial_id + ",type=env,target=INTELLIMAN_READER_TRIAL",
                   secret(pod, "reader-hook", "WHATSAPP_READER_WEBHOOK_KEY"),
                   secret(pod, "reader-operator", "WHATSAPP_READER_OPERATOR_KEY"),
                   "-e", "INTELLIMAN_READER_TRIAL_STAGE=TEST", "--entrypoint=/usr/local/bin/node", WAHA,
                   "/opt/intelliman/scripts/direct/edge/reader-trial-gate.cjs")
        if reader:
            watcher.extend([secret(pod, "reader-key", "WHATSAPP_READER_WAHA_API_KEY"),
                            secret(pod, "reader-hook", "WHATSAPP_READER_WEBHOOK_KEY"),
                            secret(pod, "reader-operator", "WHATSAPP_READER_OPERATOR_KEY")])
            hook_port = 8088 if reader_trial else 8080
            podman(*create, "--name", pod + "-reader",
                   "--volume", f"{volume}:/app/.sessions:nocreate,nocopy",
                   secret(pod, "reader-key-hash", "WAHA_API_KEY"), secret(pod, "reader-hook", "WHATSAPP_HOOK_HMAC_KEY"),
                   "-e", "WHATSAPP_DEFAULT_ENGINE=NOWEB", "-e", "WAHA_LOCAL_STORE_BASE_DIR=/app/.sessions",
                   "-e", "WAHA_NAMESPACE=metadata", "-e", "WAHA_PRINT_QR=False",
                   "-e", "WAHA_WORKER_RESTART_SESSIONS=False", "-e", "WHATSAPP_RESTART_ALL_SESSIONS=False",
                   "-e", "WAHA_DASHBOARD_ENABLED=False", "-e", "WHATSAPP_SWAGGER_ENABLED=False",
                   "-e", f"WHATSAPP_HOOK_URL=http://127.0.0.1:{hook_port}/events/whatsapp/reader",
                   "-e", "WHATSAPP_HOOK_EVENTS=message", "-e", "WHATSAPP_HOOK_RETRIES_ATTEMPTS=0",
                   "--entrypoint=/usr/bin/tini", WAHA, "--", "flock", "--no-fork", "--nonblock",
                   "--conflict-exit-code", "73", "/app/.sessions/.owner", "/entrypoint.sh")

        storage = "https://intellimanstd" + suffix
        podman(*create, "--name", pod + "-server", "--user=1654:1654",
               f"--secret={settings_id},type=mount,target=/app/appsettings.Production.json,uid=1654,gid=1654,mode=0400",
               *azure(pod, "storage"), "-e", "AZURE_TOKEN_CREDENTIALS=WorkloadIdentityCredential", *watcher,
               "-e", "ASPNETCORE_ENVIRONMENT=Production", "-e", "ASPNETCORE_URLS=http://127.0.0.1:8080",
               "-e", "Intelliman__Role=Edge", "-e", f"Intelliman__Environment={environment}",
               "-e", "Intelliman__PipelineMode=Direct", "-e", "Intelliman__Direct__Enabled=true",
               "-e", "Intelliman__Dapr__PubSubName=intelliman-edge-queues", "-e", "DAPR_HTTP_PORT=3500",
               "-e", f"Intelliman__Storage__ApplicationState={storage}.table.core.windows.net",
               "-e", f"Intelliman__Storage__Media={storage}.blob.core.windows.net",
               "-e", f"Intelliman__Watchers__FacebookPage__Enabled={str(pages).lower()}",
               "-e", f"Intelliman__Watchers__FacebookPage__Polling__Enabled={str(pages).lower()}",
               "-e", f"Intelliman__Watchers__WhatsApp__Enabled={str(reader).lower()}",
               "-e", f"Intelliman__Watchers__WhatsApp__Capture__Enabled={str(reader).lower()}",
               "-e", "Intelliman__Watchers__WhatsApp__Waha__Port=3000", image)
    # Podman resolves the ID first but copies the data by name during create.
    # Recheck metadata only. Never start or replace a partially staged pod.
    name = pod + "-settings"
    if podman("secret", "inspect", "--format", "{{.ID}} {{.Spec.Name}}", name) != settings_id + " " + name:
        raise ValueError("Edge settings changed while staging.")
    if reader_trial:
        name = pod + "-reader-trial"
        if podman("secret", "inspect", "--format", "{{.ID}} {{.Spec.Name}}", name) != reader_trial_id + " " + name:
            raise ValueError("The private TEST rehearsal scope changed while staging.")


def stage_registered_monitor(context, daprd):
    """Internal stopped TEST stage seam for a separately admitted exact package.

    No new operational CLI, registration, journal writer, private settings
    acquisition or host intake is provided. Existing hosted/legacy paths remain
    separate; real use still requires an independently authorized current method.
    """
    if _NATIVE_MONITOR_CONTEXT.get() is not None:
        raise ValueError("Nested monitor native context refused.")
    selected = context.package.summary
    record = selected["monitorRecord"]
    if (record["role"] != "monitor" or record["environment"] != "TEST"
            or record["queueContract"] != INDEPENDENT_CONTRACT or context.profile not in ("pages", "reader", "both")):
        raise ValueError("Expected exact independent TEST monitor context.")
    context.hold_daprd(daprd, DAPR_SHA256)
    context.begin_stage(__file__)
    token = _NATIVE_MONITOR_CONTEXT.set(context)
    succeeded = False
    try:
        stage("TEST", context.profile, record["image"], daprd, queue_contract=INDEPENDENT_CONTRACT,
              expected_monitor_release_sha256=selected["monitorRecordSha256"])
        succeeded = True
    finally:
        _NATIVE_MONITOR_CONTEXT.reset(token)
        context.end_stage(succeeded)
    return context.stage_summary()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("environment", choices=("TEST", "PROD"))
    parser.add_argument("profile", choices=("pages", "pages-trial", "reader", "reader-trial", "both"))
    parser.add_argument("image")
    parser.add_argument("daprd", type=Path)
    parser.add_argument("--queue-contract", choices=(INDEPENDENT_CONTRACT,),
                        help="Explicit independent monitor staging; omit only for historical legacy compatibility.")
    args = parser.parse_args()
    try:
        stage(args.environment, args.profile, args.image, args.daprd, queue_contract=args.queue_contract)
    except (ComponentCheckError, RouteCheckError) as error:
        sys.exit(str(error))
    except (ValueError, OSError, subprocess.SubprocessError):
        sys.exit("Edge staging incomplete. Keep the pod stopped and inspect prerequisites and local state before any further action.")
    print("Edge pod staged. No container started.")
