"""Pure, held mixed-route access-model comparison for IM-120/#26 and #185.

Compare complete, independently scoped management metadata to an explicit
selected common-model plan. Never change the established Direct-only checker,
install permissions, call Azure, or infer effective data-plane authority.
Neither a matching model nor this module's unit tests admit any operation.
"""
from dataclasses import dataclass
import re
from uuid import UUID

TABLE_READER = "76199698-9eea-4c19-bc75-cec21354c6b6"
TABLE_WRITER = "0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3"
BLOB_READER = "2a2b9908-6ea1-4ae2-8e65-a410df84e7d1"
BLOB_WRITER = "ba92f5b4-2d11-453d-a403-e96b0029c9fe"
BUS_SENDER = "69a216fc-b8fb-44d8-bc22-1f3c2cd27a39"
BUS_RECEIVER = "4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0"
BUS_OWNER = "090c5cfd-751d-490a-894a-3ce6f1109419"
BUS_DATA = {BUS_SENDER, BUS_RECEIVER, BUS_OWNER}
PURPOSES = ("edgeStorage", "edgePublisher", "dispatcher", "preprocessor")
CAPABILITIES = frozenset(("publication", "replay", "history", "dashboard", "notices", "control"))
DISPATCH = "dispatchpostcommand"
PREPROCESS = "preprocesspostcommand"
ASSIGNMENT = "/providers/Microsoft.Authorization/roleAssignments/"
DEFINITION = "/providers/Microsoft.Authorization/roleDefinitions/"
MAX_ROWS = 512
# 2022-04-01 RoleAssignment REST shape, and the explicitly flattened az role
# assignment list projection. Never silently ignore alternate authority fields.
ROLE_PROPERTIES = frozenset(("principalId", "principalType", "roleDefinitionId", "scope",
                             "condition", "conditionVersion", "delegatedManagedIdentityResourceId",
                             "description", "createdBy", "createdOn", "updatedBy", "updatedOn"))
ROLE_FIELDS = frozenset(("id", "name", "type", "systemData"))
SYSTEM_FIELDS = frozenset(("createdAt", "createdBy", "createdByType", "lastModifiedAt",
                           "lastModifiedBy", "lastModifiedByType"))
NON_AUTHORITY_FIELDS = frozenset(("description", "createdBy", "createdOn", "updatedBy", "updatedOn"))
CLI_NAMES = frozenset(("principalName", "roleDefinitionName"))


class Unconfirmed(ValueError):
    """The supplied projection is incomplete or not interpretable."""


def require(condition):
    if condition is not True:
        raise Unconfirmed("Mixed-route access metadata is unconfirmed.")


def guid(value):
    require(type(value) is str and bool(re.fullmatch(
        r"[A-Fa-f0-9]{8}-(?:[A-Fa-f0-9]{4}-){3}[A-Fa-f0-9]{12}", value)))
    result = UUID(value)
    require(result.int != 0)
    return str(result)


def valid_name(value, pattern):
    return type(value) is str and value.isascii() and bool(re.fullmatch(pattern, value))


def same(left, right):
    return (type(left) is str and type(right) is str and left.isascii() and right.isascii()
            and left.lower() == right.lower())


@dataclass(frozen=True)
class SelectedPlan:
    # Environment ownership and the mapping from these four independently
    # verified role identities to principal IDs belong to the caller's exact
    # model/receipt. Environment name does not infer privileges or credential scope.
    environment: str
    subscription_id: str
    resource_group: str
    storage_account: str
    namespace: str
    principals: tuple
    prepared: frozenset
    # Existing, explicit TEST owner's *specific* subscription grant only.
    # This is not an application grant or an inferred role from a username.
    designated_test_owner: tuple | None = None

    @property
    def subscription(self):
        return "/subscriptions/" + guid(self.subscription_id)

    @property
    def group(self):
        return self.subscription + "/resourceGroups/" + self.resource_group

    @property
    def bus(self):
        return self.group + "/providers/Microsoft.ServiceBus/namespaces/" + self.namespace

    def resource(self, family, name):
        if family == "queue":
            return self.bus + "/queues/" + name
        storage = self.group + "/providers/Microsoft.Storage/storageAccounts/" + self.storage_account
        if family == "table":
            return storage + "/tableServices/default/tables/" + name
        if family == "media":
            return storage + "/blobServices/default/containers/" + name
        raise Unconfirmed("Unknown mixed-route model resource family.")

    def validate(self):
        require(type(self.environment) is str and self.environment in ("TEST", "PROD"))
        guid(self.subscription_id)
        require(valid_name(self.resource_group, r"[A-Za-z0-9_.()\-]{1,90}")
                and not self.resource_group.endswith("."))
        require(valid_name(self.storage_account, r"[a-z0-9]{3,24}")
                and valid_name(self.namespace, r"[a-z][a-z0-9-]{4,48}[a-z0-9]"))
        require(type(self.principals) is tuple and len(self.principals) == len(PURPOSES))
        owners = tuple(guid(v) for v in self.principals)
        require(len(set(owners)) == len(PURPOSES))
        # Publication is a selected prepared capability for this durable
        # mixed-route model. Other previously prepared overlays are explicit,
        # independent selections; their grants never follow from runtime flags.
        require(type(self.prepared) is frozenset and self.prepared <= CAPABILITIES
                and "publication" in self.prepared)
        if self.designated_test_owner is not None:
            require(self.environment == "TEST" and type(self.designated_test_owner) is tuple
                    and len(self.designated_test_owner) == 2)
            owner, assignment = (guid(v) for v in self.designated_test_owner)
            require(owner not in owners)
        return dict(zip(PURPOSES, owners, strict=True))


@dataclass(frozen=True)
class GrantSpec:
    label: str
    purpose: str
    family: str
    resource: str
    role: str


def spec(label, purpose, family, resource, role):
    return GrantSpec(label, purpose, family, resource, role)


# Same six ordinary switches as DirectAccess.bicep. This model is separate;
# the Direct-only policy must continue to reject mixed-route-only grants.
DIRECT = (
    spec("directEdgePublish", "edgePublisher", "queue", DISPATCH, BUS_SENDER),
    spec("directDispatcherReceive", "dispatcher", "queue", DISPATCH, BUS_RECEIVER),
    spec("directDispatcherMedia", "dispatcher", "media", "intelliman-media", BLOB_READER),
    spec("directEdgeMedia", "edgeStorage", "media", "intelliman-media", BLOB_WRITER),
    spec("directEdgeObservations", "edgeStorage", "table", "SourceObservations", TABLE_WRITER),
    spec("directEdgeProgress", "edgeStorage", "table", "FacebookPollProgress", TABLE_WRITER),
)
# Exact common PreprocessorHost.bicep conditional assignments. Inert/standby
# resource preparation is not proof that route consumption is enabled.
PREPROCESSOR = (
    spec("preprocessEdgeInput", "edgeStorage", "table", "PreprocessInputs", TABLE_WRITER),
    spec("preprocessEdgeQueue", "edgePublisher", "queue", PREPROCESS, BUS_SENDER),
    spec("preprocessInput", "preprocessor", "table", "PreprocessInputs", TABLE_WRITER),
    spec("preprocessResult", "preprocessor", "table", "RewriteResults", TABLE_WRITER),
    spec("preprocessPublication", "preprocessor", "table", "PublicationIntents", TABLE_WRITER),
    spec("preprocessMedia", "preprocessor", "media", "intelliman-media", BLOB_WRITER),
    spec("preprocessReceive", "preprocessor", "queue", PREPROCESS, BUS_RECEIVER),
    spec("preprocessDispatch", "preprocessor", "queue", DISPATCH, BUS_SENDER),
    spec("preprocessDispatcherInput", "dispatcher", "table", "PreprocessInputs", TABLE_READER),
    spec("preprocessDispatcherResult", "dispatcher", "table", "RewriteResults", TABLE_READER),
)
PREPARED = {
    "publication": (
        spec("publicationEdgeIntent", "edgeStorage", "table", "PublicationIntents", TABLE_WRITER),
        spec("publicationDispatcherIntent", "dispatcher", "table", "PublicationIntents", TABLE_WRITER),
        spec("publicationDispatcherTarget", "dispatcher", "table", "TargetDeliveries", TABLE_WRITER),
        spec("publicationDispatcherSend", "dispatcher", "queue", DISPATCH, BUS_SENDER),
    ),
    "replay": (spec("replayDispatcher", "dispatcher", "table", "OperatorReplayExecutions", TABLE_WRITER),),
    "history": (
        spec("historyEdgeCoverage", "edgeStorage", "table", "SourceHistoryCoverage", TABLE_WRITER),
        spec("historyEdgeWatermarks", "edgeStorage", "table", "SourceHistoryWatermarks", TABLE_WRITER),
    ),
    "dashboard": (
        spec("dashboardDispatcherObservations", "dispatcher", "table", "SourceObservations", TABLE_READER),
        spec("dashboardDispatcherProgress", "dispatcher", "table", "FacebookPollProgress", TABLE_READER),
    ),
    "notices": (
        spec("noticesEdge", "edgeStorage", "table", "SessionRecoveryNotices", TABLE_WRITER),
        spec("noticesDispatcher", "dispatcher", "table", "SessionRecoveryNotices", TABLE_WRITER),
    ),
    "control": (spec("controlDispatcher", "dispatcher", "table", "RecoveryControl", TABLE_WRITER),),
}


def selected_grants(plan):
    require(type(plan) is SelectedPlan)
    owners = plan.validate()
    specs = DIRECT + PREPROCESSOR + tuple(
        g for capability in sorted(plan.prepared) for g in PREPARED[capability])
    result = {}
    for g in specs:
        key = (owners[g.purpose], plan.resource(g.family, g.resource).lower(), g.role)
        require(key not in result and g.label not in result.values())
        result[key] = g.label
    return result


@dataclass(frozen=True)
class Assignment:
    instance: str
    principal: str
    scope: str
    role: str
    principal_type: str
    conditions: tuple

    @property
    def unconditional(self):
        return self.conditions == ("", "", "")

    @property
    def key(self):
        return self.principal, self.scope, self.role


def alphanumeric_ends(name, allowed, maximum):
    return (1 <= len(name) <= maximum and bool(re.fullmatch(allowed, name))
            and name[0].isalnum() and name[-1].isalnum())


def known_provider_path(provider, pairs):
    kinds = tuple(kind for kind, _ in pairs)
    names = tuple(name for _, name in pairs)
    if provider == "microsoft.servicebus":
        # Only the reviewed, simple ARM path forms can be unambiguously
        # interpreted. Service Bus also supports slash-bearing entity names;
        # do not infer a different resource or follow an ambiguous path.
        if kinds[:1] != ("namespaces",) or not valid_name(names[0], r"[a-z][a-z0-9-]{4,48}[a-z0-9]"):
            return False
        if len(kinds) == 1:
            return True
        if kinds == ("namespaces", "disasterrecoveryconfigs"):
            return valid_name(names[1], r"[a-z][a-z0-9-]{4,48}[a-z0-9]")
        rule_path = (("namespaces", "authorizationrules"),
                     ("namespaces", "queues", "authorizationrules"),
                     ("namespaces", "topics", "authorizationrules"),
                     ("namespaces", "topics", "subscriptions"),
                     ("namespaces", "topics", "subscriptions", "rules"))
        if kinds[1] in ("queues", "topics"):
            if not alphanumeric_ends(names[1], r"[a-z0-9._-]+", 260):
                return False
            if len(kinds) == 2:
                return True
        if kinds in rule_path:
            rule_names = names[1:] if kinds[1] == "authorizationrules" else names[2:]
            return all(alphanumeric_ends(name, r"[a-z0-9._-]+", 50) for name in rule_names)
        return False
    if provider == "microsoft.storage":
        if kinds[:1] != ("storageaccounts",) or not valid_name(names[0], r"[a-z0-9]{3,24}"):
            return False
        if len(kinds) == 1:
            return True
        service_child = {"blobservices": "containers", "tableservices": "tables",
                         "fileservices": "shares", "queueservices": "queues"}
        if names[1] != "default":
            return False
        if kinds == ("storageaccounts", "managementpolicies"):
            return True
        if kinds[1] not in service_child:
            return False
        if len(kinds) == 2:
            return True
        if kinds != ("storageaccounts", kinds[1], service_child[kinds[1]]):
            return False
        if kinds[1] == "tableservices":
            return valid_name(names[2], r"[a-z][a-z0-9]{2,62}")
        return (3 <= len(names[2]) <= 63 and "--" not in names[2]
                and alphanumeric_ends(names[2], r"[a-z0-9-]+", 63))
    # Other providers are only distinguished as another lexical resource
    # scope. Their service-specific semantics are not interpreted or attested.
    return True


def resource_path_tail_valid(parts):
    # ARM IDs below a resource group have provider + type/name pairs. Nested
    # extension resources can introduce another provider after a whole pair.
    index = 0
    while index < len(parts):
        if index + 3 >= len(parts) or parts[index] != "providers":
            return False
        provider = parts[index + 1]
        if not re.fullmatch(r"[a-z0-9][a-z0-9.\-]*[.][a-z0-9.\-]+", provider):
            return False
        index += 2
        pairs = []
        while index < len(parts) and parts[index] != "providers":
            if index + 1 >= len(parts) or not re.fullmatch(r"[a-z][a-z0-9.\-]*", parts[index]):
                return False
            pairs.append((parts[index], parts[index + 1]))
            index += 2
        if not pairs or not known_provider_path(provider, pairs):
            return False
    return True


def normalized_scope(plan, scope, inherited):
    # This comparison receives the exact selected group and its inherited
    # assignments, never arbitrary tenant/resource scopes. A management group
    # or other unprojectable ancestor makes completeness unconfirmed.
    require(type(scope) is str and scope.isascii() and len(scope) <= 2048
            and bool(re.fullmatch(r"/[A-Za-z0-9_.()@\-]+(?:/[A-Za-z0-9_.()@\-]+)*", scope))
            and not any(s in (".", "..") for s in scope.split("/")))
    norm = scope.lower()
    group, subscription = plan.group.lower(), plan.subscription.lower()
    if inherited:
        require(norm in (group, subscription))
    else:
        require(norm == group or (norm.startswith(group + "/providers/")
                 and resource_path_tail_valid(norm[len(group) + 1:].split("/"))))
    return norm


def role_id(plan, value):
    require(type(value) is str and value.isascii())
    for prefix in (DEFINITION, plan.subscription + DEFINITION):
        if value.lower().startswith(prefix.lower()):
            return guid(value[len(prefix):])
    raise Unconfirmed("Role definition scope is unconfirmed.")


def bounded_text(value):
    return value is None or (type(value) is str and len(value) <= 8192)


def check_read_metadata(row, properties):
    # Creation/update metadata is recognized but does not determine authority.
    require(all(bounded_text(properties.get(field)) for field in NON_AUTHORITY_FIELDS))
    system = row.get("systemData")
    require(system is None or (type(system) is dict and set(system) <= SYSTEM_FIELDS
                               and all(bounded_text(value) for value in system.values())))


def normalize(plan, row, inherited):
    require(type(row) is dict)
    if inherited:
        require(set(row) <= ROLE_FIELDS | ROLE_PROPERTIES | CLI_NAMES
                and ("type" not in row or same(row["type"], "Microsoft.Authorization/roleAssignments"))
                and all(row.get(field) in (None, "") for field in CLI_NAMES))
        p = row
    else:
        require(set(row) <= ROLE_FIELDS | {"properties"}
                and same(row.get("type"), "Microsoft.Authorization/roleAssignments")
                and type(row.get("properties")) is dict)
        p = row["properties"]
        require(set(p) <= ROLE_PROPERTIES)
    check_read_metadata(row, p)
    scope = normalized_scope(plan, p.get("scope"), inherited)
    identifier = row.get("id")
    require(type(identifier) is str and identifier.isascii())
    prefix = scope + ASSIGNMENT.lower()
    require(identifier.lower().startswith(prefix))
    assignment = guid(identifier[len(prefix):])
    require(same(identifier, prefix + assignment))
    if not inherited or "name" in row:
        require(guid(row.get("name")) == assignment)
    # Explicit alternative condition/delegation text is evidence of a
    # different assignment; malformed fields cannot be normalized as absent.
    options = []
    for field in ("condition", "conditionVersion", "delegatedManagedIdentityResourceId"):
        value = p.get(field)
        require(bounded_text(value))
        options.append("" if value is None else value)
    principal_type = p.get("principalType")
    require(type(principal_type) is str and principal_type in
            {"ServicePrincipal", "User", "Group", "ForeignGroup", "Device", "AgentUser", "AgentServicePrincipal"})
    return Assignment(assignment, guid(p.get("principalId")), scope,
                      role_id(plan, p.get("roleDefinitionId")), principal_type, tuple(options))


def normalized_inventory(plan, direct, inherited):
    # Explicitly complete observations supplied by the independent read-only
    # collector. Do not accept paginated/partial/error envelopes as absent.
    require(type(direct) is dict and set(direct) <= {"value", "nextLink"}
            and type(direct.get("value")) is list and direct.get("nextLink") is None
            and type(inherited) is list and len(direct["value"]) <= MAX_ROWS
            and len(inherited) <= MAX_ROWS)
    rows = {}
    group_observations = []
    for origin, raw in ((False, direct["value"]), (True, inherited)):
        group_rows = set()
        seen = set()
        for value in raw:
            row = normalize(plan, value, origin)
            require(row.instance not in seen)
            seen.add(row.instance)
            # A group assignment may legitimately be present in both reads.
            # It must describe the same selected resource and grant.
            require(row.instance not in rows or rows[row.instance] == row)
            rows[row.instance] = row
            if row.scope == plan.group.lower():
                group_rows.add(row.instance)
        group_observations.append(group_rows)
    # The two explicitly complete snapshots overlap at the exact group. Do
    # not infer a stable inventory from conflicting observed sets.
    require(group_observations[0] == group_observations[1])
    return tuple(rows.values())


def owner_exception(plan, row):
    if plan.designated_test_owner is None:
        return False
    principal, assignment = tuple(guid(v) for v in plan.designated_test_owner)
    return (row.principal == principal and row.instance == assignment and row.scope == plan.subscription.lower()
            and row.role == BUS_OWNER and row.principal_type == "User" and row.unconditional)


def affects_queue(plan, row):
    if row.role not in BUS_DATA:
        return False
    return any(q == row.scope or q.startswith(row.scope + "/")
               for q in (plan.resource("queue", name).lower() for name in (DISPATCH, PREPROCESS)))


def compare(plan, direct, inherited, *, direct_group, inherited_query_group,
            scoped_identity_binding_verified, complete_direct, complete_inherited):
    """Redacted structural evidence only; no network, permissions or operation.

    Completeness, original scope and identity binding are separate evidence
    prerequisites from the trusted read-only collector, not synthesized here.
    No role/group membership or custom-role effective access is proven.
    """
    result = {
        "schema": 1, "comparison": "unconfirmed",
        "expectedAssignmentsPresent": None,
        "unexpectedNamedAssignmentsPresent": None,
        "unexpectedVisibleQueueAssignmentsPresent": None,
        "designatedTestOwnerObserved": None,
        "effectiveDataPlaneAuthorityProven": False,
        "representativeRuntimeAcceptance": False,
        "resourceMutation": False,
        "deploymentAuthorized": False,
    }
    try:
        expected = selected_grants(plan)
        owners = set(plan.validate().values())
        require(same(direct_group, plan.group) and same(inherited_query_group, plan.group))
        require(all(v is True for v in (scoped_identity_binding_verified, complete_direct, complete_inherited)))
        rows = normalized_inventory(plan, direct, inherited)
        matched = set()
        extra = queue_extra = False
        designated = False
        for row in rows:
            if row.principal in owners:
                ok = (row.key in expected and row.key not in matched
                      and row.principal_type == "ServicePrincipal" and row.unconditional)
                if ok:
                    matched.add(row.key)
                else:
                    extra = True
                    if affects_queue(plan, row):
                        queue_extra = True
            elif affects_queue(plan, row):
                if owner_exception(plan, row):
                    designated = True
                else:
                    queue_extra = True
        presence = {label: key in matched for key, label in sorted(expected.items(), key=lambda pair: pair[1])}
        result.update(
            comparison="matched-selected-model" if all(presence.values()) and not extra and not queue_extra else "different",
            expectedAssignmentsPresent=presence, unexpectedNamedAssignmentsPresent=extra,
            unexpectedVisibleQueueAssignmentsPresent=queue_extra,
            designatedTestOwnerObserved=designated,
        )
    except (ValueError, TypeError, KeyError, AttributeError):
        pass
    return result
