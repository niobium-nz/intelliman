"""Private original-byte TEST onboarding-operator inventory, not admission.

No entry point or operational caller. A future protected caller separately
qualifies current exact native context, ARM credential, installed release and
private custody. This source never opens a window or interacts with accounts.
"""
from dataclasses import asdict, dataclass, field
import hashlib
import http.client
import json
import os
import re
import ssl
import time
import uuid

from azure_onboarding_window import TAG_API, power, scoped_app
from hosted_operator_policy import (APP_API, AUTH_API, Expected, checked_template,
                                    native_policy, selected_host, validate)
from independent_sender_native_receipts import (
    _MAX_BODY_BYTES, _MAX_NODES, _MAX_PAGES, _MAX_TOTAL_BYTES,
    _clean_metadata, _continuation, _parse_raw, _preflight, _sha,
)
from independent_sender_native_producer import _headers, _remaining
from onboarding_release_schema import COMMON
from onboarding_window import ALL_KEYS, Lease

_HOST = "management.azure.com"
_ORIGIN = "https://" + _HOST
_NAME = "intelliman-onboarding-test"
_STABLE_HOST = "test.intelliman.niobium.co.nz"
_REVISION = re.compile(_NAME + r"--[a-z0-9-]+")
_HEX = re.compile(r"[a-f0-9]{64}")
_BEARER = re.compile(r"[A-Za-z0-9._~+/-]+=*")
_PROVIDER_ID = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
_FAILURE = "TEST onboarding operator native inventory is unconfirmed."
_MAX_REVISIONS = 2048
_DEADLINE = 120
_READ_BLOCK = 65536
_SINGLETONS = ("desired-before", "auth-before", "tags-before",
               "desired-after", "auth-after", "tags-after")
# These are fields interpreted by this module and the unchanged hosted
# operator validator. Unrelated native fields remain opaque, body-pinned.
_INTERPRETED = frozenset("""
id name type location identity userAssignedIdentities clientId properties
environmentId provisioningState workloadProfileName runningStatus
configuration template latestRevisionName latestReadyRevisionName
activeRevisionsMode dapr enabled ingress external allowInsecure targetPort
transport additionalPortMappings fqdn customDomains bindingType certificateId
secrets scale minReplicas maxReplicas rules containers initContainers
image command args env value secretRef resources cpu memory ephemeralStorage
volumes storageType storageName volumeMounts volumeName mountPath subPath
active replicas provisioningError platform globalValidation
unauthenticatedClientAction redirectToProvider excludedPaths httpSettings
requireHttps identityProviders azureActiveDirectory customOpenIdConnectProviders
registration clientSecretSettingName openIdIssuer validation allowedAudiences
defaultAuthorizationPolicy allowedPrincipals identities groups allowedApplications
login tokenStore allowedExternalRedirectUrls tags nextLink
""".split())


@dataclass(frozen=True, slots=True)
class _ReadScope:
    expected: Expected = field(repr=False)
    observation_identity_sha256: str
    caller_scope_sha256: str
    account_scope_sha256: str
    release_record_sha256: str


@dataclass(frozen=True, slots=True)
class _Request:
    role: str
    ordinal: int
    name: str | None = field(repr=False)
    link: str | None = field(repr=False)
    parent_sha256: str | None
    predecessor_sha256: str | None
    target: str = field(repr=False)
    route_sha256: str


@dataclass(frozen=True, slots=True)
class _Response:
    role: str
    ordinal: int
    parent_sha256: str | None
    predecessor_sha256: str | None
    route_sha256: str
    client_request_sha256: str
    native_request_sha256: str
    response_reference_sha256: str
    status: int
    length: int
    sha256: str
    raw: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class _UnqualifiedInventory:
    observation_scope_sha256: str
    terminal_category: str
    revision_count: int
    observed_replica_count: int
    selected_revision_sha256: str
    observation_candidate_sha256: str
    receipts: tuple[_Response, ...] = field(repr=False)

    @property
    def actual_provenance_verified(self): return False
    @property
    def actual_completeness_verified(self): return False
    @property
    def actual_currentness_verified(self): return False
    @property
    def actual_stopped_release_verified(self): return False
    @property
    def actual_binding_verified(self): return False
    @property
    def authority_verified(self): return False


def _require(ok):
    if not ok:
        raise ValueError(_FAILURE)


def _digest(role, value):
    return hashlib.sha256(b"intelliman-test-onboarding-native-observation-v1\0"
                          + role.encode("ascii") + b"\0"
                          + json.dumps(value, sort_keys=True, ensure_ascii=True,
                                       allow_nan=False, separators=(",", ":")).encode("ascii")).hexdigest()


def _pin(value):
    _require(type(value) is str and _HEX.fullmatch(value) is not None
             and value != "0" * 64)
    return value


def _scope_digest(scope):
    _require(type(scope) is _ReadScope and type(scope.expected) is Expected)
    model = scope.expected
    # Exact existing role model only, never a generic caller/URL selector.
    model.__post_init__()
    _require(model.stage == "TEST" and model.schema == COMMON
             and model.name == _NAME and model.stable_host == _STABLE_HOST
             and APP_API == AUTH_API == "2025-07-01" and TAG_API == "2021-04-01")
    pins = [_pin(scope.observation_identity_sha256), _pin(scope.caller_scope_sha256),
            _pin(scope.account_scope_sha256), _pin(scope.release_record_sha256)]
    _require(len(set(pins)) == len(pins))
    return _digest("scope", [asdict(model), *pins])


def _revision_name(name):
    _require(type(name) is str and len(name) <= 128 and _REVISION.fullmatch(name))
    return name


def _revision_identity(model, name):
    return _digest("revision", (model.app_id + "/revisions/" + _revision_name(name)).lower())


def _request(scope, role, ordinal, *, name=None, link=None, predecessor=None):
    _scope_digest(scope)
    model = scope.expected
    base = model.app_id
    _require(type(ordinal) is int and 1 <= ordinal <= _MAX_REVISIONS)
    parent = None
    if role in _SINGLETONS:
        _require(ordinal == 1 and name is None and link is None and predecessor is None)
        suffix = ("" if role.startswith("desired") else "/authConfigs/current"
                  if role.startswith("auth") else "/providers/Microsoft.Resources/tags/default")
        target = base + suffix + "?api-version=" + (TAG_API if role.startswith("tags") else APP_API)
    elif role == "revision-page":
        _require(ordinal <= _MAX_PAGES and name is None
                 and (link is None) == (ordinal == 1) and (predecessor is None) == (ordinal == 1))
        if ordinal == 1:
            target = base + "/revisions?api-version=" + APP_API
        else:
            _pin(predecessor)
            _continuation(base, link)
            # Preserve the exact accepted provider-issued target, not a
            # reconstructed/decoded cursor or a filtered scope.
            target = link[len(_ORIGIN):]
    elif role in ("selected-point", "replica-collection"):
        _require(link is None and predecessor is None
                 and (ordinal == 1 if role == "selected-point" else ordinal <= _MAX_REVISIONS))
        parent = _revision_identity(model, name)
        target = base + "/revisions/" + name + ("/replicas" if role == "replica-collection" else "")
        target += "?api-version=" + APP_API
    else:
        raise ValueError(_FAILURE)
    return _Request(role, ordinal, name, link, parent, predecessor, target, _sha(target.encode("ascii")))


def _https_read(scope, request, bearer, client_id, deadline, maximum):
    _require(type(request) is _Request and request == _request(
        scope, request.role, request.ordinal, name=request.name, link=request.link,
        predecessor=request.predecessor_sha256))
    _require(type(bearer) is str and 0 < len(bearer) <= 16384 and _BEARER.fullmatch(bearer)
             and type(client_id) is str and re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", client_id)
             and type(maximum) is int and 0 < maximum <= _MAX_BODY_BYTES)
    _require("SSL_CERT_FILE" not in os.environ and "SSL_CERT_DIR" not in os.environ)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    _require(context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
             and context.keylog_filename is None)
    connection = http.client.HTTPSConnection(_HOST, timeout=_remaining(deadline), context=context)
    try:
        connection.set_debuglevel(0)
        connection.request("GET", request.target, headers={"Authorization": "Bearer " + bearer,
                           "Accept": "application/json", "Accept-Encoding": "identity",
                           "x-ms-client-request-id": client_id})
        socket = connection.sock
        _require(socket is not None)
        socket.settimeout(_remaining(deadline))
        with connection.getresponse() as response:
            _remaining(deadline)
            size, provider_id = _headers(response, client_id, maximum)
            chunks, total = [], 0
            while total < size:
                socket.settimeout(_remaining(deadline))
                chunk = response.read1(min(_READ_BLOCK, size - total))
                _remaining(deadline)
                _require(type(chunk) is bytes and 0 < len(chunk) <= min(_READ_BLOCK, size - total))
                chunks.append(chunk)
                total += len(chunk)
            _require(total == size and response.length == 0 and response.isclosed())
            return b"".join(chunks), provider_id
    finally:
        connection.close()


def _clean_tree(value):
    # Strict JSON rejects duplicate decoded keys. Refuse noncanonical
    # spellings of fields interpreted by the existing exact role validator,
    # including optional ones; do not interpret unrelated field values.
    stack = [value]
    while stack:
        item = stack.pop()
        if type(item) is dict:
            _clean_metadata(item, _INTERPRETED)
            folded = [k.casefold() for k in item]
            _require(len(folded) == len(set(folded)))
            stack.extend(item.values())
        elif type(item) is list:
            stack.extend(item)


class _Budget:
    def __init__(self, scope, bearer):
        self.scope, self.bearer = scope, bearer
        self.scope_sha = _scope_digest(scope)
        _require(type(bearer) is str and 0 < len(bearer) <= 16384 and _BEARER.fullmatch(bearer))
        self.deadline = time.monotonic() + _DEADLINE
        self.bytes = self.nodes = 0
        self.occurrences, self.routes, self.ids = set(), {}, set()
        self.receipts = []

    def read(self, request):
        occurrence = (request.role, request.ordinal)
        _require(occurrence not in self.occurrences and self.nodes < _MAX_NODES)
        prior = self.routes.get(request.route_sha256)
        # Only the three deliberate named before/after fences share URLs.
        _require(prior is None or (request.role.endswith("-after") and
                 prior == (request.role.removesuffix("-after") + "-before", 1)))
        maximum = min(_MAX_BODY_BYTES, _MAX_TOTAL_BYTES - self.bytes)
        _require(maximum > 0)
        client = str(uuid.uuid4())
        _require(client.casefold() not in self.ids)
        raw, native = _https_read(self.scope, request, self.bearer, client, self.deadline, maximum)
        _remaining(self.deadline)
        _require(type(raw) is bytes and 0 < len(raw) <= maximum
                 and type(native) is str and _PROVIDER_ID.fullmatch(native)
                 and native.casefold() != client.casefold() and native.casefold() not in self.ids)
        nodes = _preflight(raw)
        self.bytes += len(raw)
        self.nodes += nodes
        _require(self.bytes <= _MAX_TOTAL_BYTES and self.nodes <= _MAX_NODES)
        value = _parse_raw(raw)
        _clean_tree(value)
        self.ids.update((client.casefold(), native.casefold()))
        self.occurrences.add(occurrence)
        self.routes[request.route_sha256] = occurrence
        body, client_sha, native_sha = _sha(raw), _digest("client-id", client), _digest("native-id", native.casefold())
        reference = _digest("response", [self.scope_sha, request.role, request.ordinal,
            request.parent_sha256, request.predecessor_sha256, request.route_sha256,
            client_sha, native_sha, 200, len(raw), body])
        receipt = _Response(request.role, request.ordinal, request.parent_sha256, request.predecessor_sha256,
            request.route_sha256, client_sha, native_sha, reference, 200, len(raw), body, raw)
        self.receipts.append(receipt)
        return receipt, value


def _app_projection(app, model):
    _require(type(app) is dict and type(app.get("id")) is str and app["id"].isascii()
             and app["id"].lower() == model.app_id.lower()
             and ("type" not in app or type(app["type"]) is str
                  and app["type"].isascii() and app["type"].lower() == "microsoft.app/containerapps"))
    p = scoped_app(app, model)
    _require(type(p) is dict and p.get("runningStatus") == "Stopped"
             and p.get("provisioningState") == "Succeeded")
    _require(selected_host(p["configuration"]["ingress"], model) == model.stable_host)
    checked_template(p["template"], model, model.stable_host)
    selected = _revision_name(p.get("latestRevisionName"))
    _require(p.get("latestReadyRevisionName") == selected)
    projection = [app.get("id"), app.get("name"), app.get("location"), app.get("identity"),
                  *(p.get(k) for k in ("environmentId", "provisioningState", "workloadProfileName",
                     "runningStatus", "configuration", "template", "latestRevisionName", "latestReadyRevisionName"))]
    return selected, projection


def _row(model, row):
    name = _revision_name(row.get("name") if type(row) is dict else None)
    p = row.get("properties")
    _require(type(row.get("id")) is str and row["id"].isascii()
             and row["id"].lower() == (model.app_id + "/revisions/" + name).lower()
             and ("type" not in row or type(row["type"]) is str and row["type"].isascii()
                  and row["type"].lower() == "microsoft.app/containerapps/revisions")
             and type(p) is dict and type(p.get("active")) is bool
             and type(p.get("replicas")) is int and p["replicas"] == 0)
    # Historical inactive revision failure is not an active failure;
    # still require its actual empty replica collection later.
    if p["active"]:
        _require(p.get("provisioningError") in (None, "")
                 and p.get("provisioningState") in (None, "Provisioned", "Succeeded"))
    return name, p["active"]


def _tag_map(value, model):
    expected = model.app_id + "/providers/Microsoft.Resources/tags/default"
    _require(type(value) is dict and type(value.get("id")) is str and value["id"].isascii()
             and value["id"].lower() == expected.lower() and type(value.get("properties")) is dict
             and ("type" not in value or type(value["type"]) is str and value["type"].isascii()
                  and value["type"].lower() == "microsoft.resources/tags"))
    tags = value["properties"].get("tags")
    _require(type(tags) is dict and len(tags) <= 50
             and all(type(k) is str and type(v) is str
                     and (k in ALL_KEYS or not k.lower().startswith("intelliman-operator-"))
                     for k, v in tags.items())
             and Lease.from_tags(tags) is None)
    return tags


def _auth(value, model):
    _require(type(value) is dict and type(value.get("id")) is str and value["id"].isascii()
             and value["id"].lower() == (model.app_id + "/authConfigs/current").lower()
             and ("type" not in value or type(value["type"]) is str and value["type"].isascii()
                  and value["type"].lower() == "microsoft.app/containerapps/authconfigs"))
    native_policy(value, model, model.stable_host)
    return value


def _exact_json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def _pages(budget, scope):
    rows, names, cursors = [], set(), set()
    page_size = None
    full_prefix = True
    ordinal, link, predecessor = 1, None, None
    while True:
        receipt, page = budget.read(_request(scope, "revision-page", ordinal, link=link,
                                            predecessor=predecessor))
        _require(type(page) is dict and set(page) in ({"value"}, {"value", "nextLink"})
                 and type(page["value"]) is list)
        items = page["value"]
        if not items:
            # Narrow new protocol-consistent category only. No positive
            # actual completeness from an older parsed prefix, or empty
            # first/short/continuing/null/blank terminal continuation.
            _require(ordinal > 1 and page_size is not None and full_prefix
                     and bool(rows) and set(page) == {"value"} and predecessor is not None)
            return rows, "terminal-empty-after-full"
        _require(len(rows) + len(items) <= _MAX_REVISIONS
                 and (page_size is None or len(items) <= page_size))
        for row in items:
            name, _ = _row(scope.expected, row)
            _require(name not in names)
            names.add(name)
            rows.append(row)
        link = page.get("nextLink")
        if link is None:
            return rows, "nonempty-final"
        size, _, cursor = _continuation(scope.expected.app_id, link)
        _require(ordinal < _MAX_PAGES and page_size in (None, size)
                 and len(items) <= size and cursor not in cursors)
        page_size = size
        full_prefix = full_prefix and len(items) == size
        cursors.add(cursor)
        predecessor = receipt.response_reference_sha256
        ordinal += 1


def _collect(scope, bearer):
    model = scope.expected
    budget = _Budget(scope, bearer)
    def singleton(role):
        return budget.read(_request(scope, role, 1))[1]
    app = singleton("desired-before")
    selected, projection = _app_projection(app, model)
    auth = _auth(singleton("auth-before"), model)
    tags = _tag_map(singleton("tags-before"), model)
    rows, terminal = _pages(budget, scope)
    active = [row for row in rows if _row(model, row)[1]]
    _require(len(active) == 1 and active[0]["name"] == selected)
    point_receipt, point = budget.read(_request(scope, "selected-point", 1, name=selected))
    _require(_row(model, point) == (selected, True)
             and point_receipt.parent_sha256 == _revision_identity(model, selected))
    # Independent point and list must agree on the checked role template.
    # Preserve existing documented optional provider-readOnly ephemeral
    # omission; two actual different quantities are contradictory.
    a = checked_template(active[0]["properties"]["template"], model, model.stable_host)
    b = checked_template(point["properties"]["template"], model, model.stable_host)
    _require(a[:2] == b[:2])
    for key in a[2]:
        left, right = a[2][key], b[2][key]
        _require(left[:2] == right[:2] and left[3:] == right[3:]
                 and left[2][:2] == right[2][:2]
                 and (left[2][2] == right[2][2] or None in (left[2][2], right[2][2])))
    for ordinal, row in enumerate(rows, start=1):
        name = row["name"]
        receipt, replicas = budget.read(_request(scope, "replica-collection", ordinal, name=name))
        _require(receipt.parent_sha256 == _revision_identity(model, name)
                 and type(replicas) is dict and set(replicas) == {"value"}
                 and type(replicas["value"]) is list and not replicas["value"])
    after = singleton("desired-after")
    selected_after, projection_after = _app_projection(after, model)
    auth_after = _auth(singleton("auth-after"), model)
    tags_after = _tag_map(singleton("tags-after"), model)
    _require(selected_after == selected
             and _exact_json(projection_after) == _exact_json(projection)
             and _exact_json(auth_after) == _exact_json(auth)
             and _exact_json(tags_after) == _exact_json(tags))
    # Existing complete stopped policy is preserved verbatim, and the
    # independently point-read selected revision must satisfy it as well.
    point_rows = [point if row["name"] == selected else row for row in rows]
    for desired, policy in ((app, auth), (after, auth_after)):
        for inventory in (rows, point_rows):
            _require(power(desired, inventory, model) == ("Stopped", 0, selected))
            result = validate(desired, policy, inventory, model, stopped=True)
            _require(result["privateRevision"] == selected and result["privateHost"] == model.stable_host)
    _remaining(budget.deadline)
    refs = [r.response_reference_sha256 for r in budget.receipts]
    _require(len(set(refs)) == len(refs))
    identity = _revision_identity(model, selected)
    candidate = _digest("inventory", [budget.scope_sha, terminal, len(rows), identity, refs])
    # Nothing verifies actual installed receipt provenance or authority here.
    return _UnqualifiedInventory(budget.scope_sha, terminal, len(rows), 0, identity,
                                 candidate, tuple(budget.receipts))


def _capture(scope, bearer):
    try:
        return _collect(scope, bearer)
    except Exception:
        raise ValueError(_FAILURE) from None
