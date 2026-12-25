"""Reopen an exact private prepared route using only same-stage catalog rows.

This is the pre-deployment reader; it neither publishes a route nor starts a
worker. A subsequent stopped installer consumes the returned private values in
the same process. Only public_summary may be emitted by a workflow.
"""
from datetime import datetime
import hashlib
import json
import re

MAX_PAYLOAD = 24 * 1024
MAX_DRAFT = 16 * 1024
ENVIRONMENTS = {"TEST": "Test", "PROD": "Prod"}


def require(condition):
    if not condition:
        raise ValueError("The exact prepared routing revision or current catalog binding was not verified.")


def match(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result)
        result[key] = value
    return result


def decoded(value, limit):
    require(isinstance(value, str) and 0 < len(value.encode("utf-16-le")) <= 2 * limit)
    result = json.loads(value, object_pairs_hook=unique)
    require(isinstance(result, dict))
    return result


def fields(value, names):
    require(isinstance(value, dict) and set(value) == set(names.split()))
    return value


def alias(value, *, source=False):
    require(match(r"[a-z0-9._-]{1,128}" if source else r"[a-z0-9][a-z0-9._-]{0,63}", value))
    return value


def identity(value):
    require(match(r"r-[a-f0-9]{64}", value))
    return value


def draft_identity(value):
    require(match(r"draft-[a-f0-9]{64}", value))
    return value


def positive(value):
    require(type(value) is int and value > 0)
    return str(value)


def stage_name(stage):
    require(stage in ENVIRONMENTS)
    return ENVIRONMENTS[stage]


def revision_id(stage, draft_id, payload_json):
    env = stage_name(stage)
    draft_identity(draft_id)
    require(isinstance(payload_json, str) and 0 < len(payload_json.encode("utf-16-le")) <= 2 * MAX_PAYLOAD)
    return "r-" + sha("intelliman/prepared-routing/v1\n" + env + "\n" + draft_id + "\n" + payload_json)


def timestamp(value):
    require(match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{7}\+00:00", value))
    datetime.fromisoformat(value)


def row(read, stage, role, family, key):
    require(role in ("Sender", "Reader") and family in ("accounts", "routing-drafts", "prepared-routing-revisions")
            or role in ("Sender", "Reader") and match(r"groups-[a-z0-9][a-z0-9._-]{0,63}", family))
    partition = stage_name(stage) + "-" + role + "-" + family
    result = read(role, partition, key)
    require(isinstance(result, dict) and result.get("PartitionKey") == partition and result.get("RowKey") == key)
    return result


def account(read, stage, role, name):
    saved = row(read, stage, role, "accounts", alias(name))
    require(saved.get("LinkState") == "Linked" and match(r"im-[a-f0-9]{32}", saved.get("RuntimeSlot"))
            and isinstance(saved.get("VerifiedAccountId"), str) and saved["VerifiedAccountId"])
    return {"accountAlias": name, "slot": saved["RuntimeSlot"], "accountFingerprint": sha(saved["VerifiedAccountId"])}


def group(read, stage, role, name, alias_name):
    saved = row(read, stage, role, "groups-" + alias(name), alias(alias_name))
    value = saved.get("GroupAddress")
    require(match(r"[0-9]{1,32}(-[0-9]{1,32})?@g\.us", value))
    return value


def reopen(read, stage, revision):
    env = stage_name(stage)
    record = row(read, stage, "Sender", "prepared-routing-revisions", identity(revision))
    require(record.get("Environment") == env and record.get("State") == "Prepared")
    timestamp(record.get("CreatedUtc"))
    draft_id = draft_identity(record.get("DraftId"))
    payload_json = record.get("PayloadJson")
    payload = fields(decoded(payload_json, MAX_PAYLOAD), "sender readers senderGroups workerSettings")
    require(revision == revision_id(stage, draft_id, payload_json))

    draft_row = row(read, stage, "Sender", "routing-drafts", draft_id)
    require(draft_row.get("Environment") == env and draft_row.get("State") == "Draft")
    timestamp(draft_row.get("CreatedUtc"))
    draft_json = draft_row.get("DraftJson")
    draft = fields(decoded(draft_json, MAX_DRAFT), "senderAccountAlias pageSettings sources routes")
    # .NET stores the same compact normalized JSON used in the nested draft
    # identity, with the property order fixed by RoutingDraftWire.
    require(draft_id == "draft-" + sha('{"schema":1,"environment":"' + env + '","draft":' + draft_json + '}'))

    sender_name = alias(draft["senderAccountAlias"])
    sender = account(read, stage, "Sender", sender_name)
    require(payload["sender"] == sender)
    reader_accounts, receiving, settings = {}, {}, {}
    sources, routes = draft["sources"], draft["routes"]
    require(isinstance(sources, list) and len(sources) > 0 and isinstance(routes, list) and len(routes) == len(sources))
    configured = set()
    pages = False
    for item in sources:
        fields(item, "kind alias pageId pageUrl watchStartUtc intervalSeconds accountAlias groupAlias")
        kind, name = item["kind"], alias(item["alias"], source=True)
        require(kind in ("FacebookPage", "WhatsApp") and (kind, name) not in configured)
        configured.add((kind, name))
        if kind == "FacebookPage":
            pages = True
            require(item["accountAlias"] is None and item["groupAlias"] is None
                    and match(r"[0-9]{1,32}", item["pageId"]) and match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", item["watchStartUtc"]))
            prefix = "Watchers:FacebookPage:Sources:" + name + ":"
            settings[prefix + "PageId"] = item["pageId"]
            settings[prefix + "WatchStartUtc"] = item["watchStartUtc"]
            if item["pageUrl"] is not None:
                require(match(r"https://www\.facebook\.com/[a-zA-Z0-9._-]{1,128}/?", item["pageUrl"]))
                settings[prefix + "Url"] = item["pageUrl"]
            if item["intervalSeconds"] is not None:
                require(type(item["intervalSeconds"]) is int and 1 <= item["intervalSeconds"] <= 86400)
                settings[prefix + "IntervalSeconds"] = str(item["intervalSeconds"])
        else:
            require(all(item[x] is None for x in ("pageId", "pageUrl", "watchStartUtc", "intervalSeconds")))
            name_account = alias(item["accountAlias"])
            if name_account not in reader_accounts:
                reader_accounts[name_account] = account(read, stage, "Reader", name_account)
            prefix = "Watchers:WhatsApp:Sources:" + name + ":"
            settings[prefix + "AccountAlias"] = name_account
            settings[prefix + "GroupId"] = group(read, stage, "Reader", name_account, item["groupAlias"])

    if pages:
        backend = fields(draft["pageSettings"], "backend intervalSeconds timeoutSeconds batchLimit")
        require(backend["backend"] in ("ScrapeCreatorsPublic", "LurkApiPublic"))
        settings["Watchers:FacebookPage:Backend"] = backend["backend"]
        for key in ("intervalSeconds", "timeoutSeconds", "batchLimit"):
            settings["Watchers:FacebookPage:Polling:" + key[0].upper() + key[1:]] = positive(backend[key])
    else:
        require(draft["pageSettings"] is None)

    named = set()
    for item in routes:
        fields(item, "alias sourceKind sourceAlias nextHop destinations rewriteProfileId rewriteProfileVersion")
        name, kind, source = alias(item["alias"], source=True), item["sourceKind"], alias(item["sourceAlias"], source=True)
        require(name not in named and (kind, source) in configured)
        named.add(name)
        configured.remove((kind, source))
        prefix = "Routes:" + kind + ":" + name + ":"
        settings[prefix + "SourceId"] = source
        hop = item["nextHop"]
        require(hop in ("Destination", "Queue"))
        settings[prefix + "NextHop:Kind"] = hop
        if hop == "Queue":
            settings[prefix + "NextHop:Queue"] = "preprocesspostcommand"
            for key, target in (("rewriteProfileId", "ProfileId"), ("rewriteProfileVersion", "ProfileVersion")):
                require(match(r"[A-Za-z0-9._-]{1,128}", item[key]))
                settings[prefix + "Preprocess:" + target] = item[key]
            destination_path = prefix + "Preprocess:Destinations:"
        else:
            require(item["rewriteProfileId"] is None and item["rewriteProfileVersion"] is None)
            destination_path = prefix + "NextHop:Destinations:"
        require(isinstance(item["destinations"], list) and item["destinations"])
        for index, destination in enumerate(item["destinations"]):
            fields(destination, "accountAlias groupAlias")
            require(destination["accountAlias"] == sender_name)
            name_group = alias(destination["groupAlias"])
            if name_group not in receiving:
                receiving[name_group] = group(read, stage, "Sender", sender_name, name_group)
            settings[destination_path + str(index) + ":AccountAlias"] = sender_name
            settings[destination_path + str(index) + ":GroupAlias"] = name_group
    require(not configured and len(set(receiving.values())) == len(receiving))
    readers = [reader_accounts[key] for key in sorted(reader_accounts)]
    # This catches a changed link, changed group, stale route, inconsistent
    # snapshot or configuration outside the allowed projection. Do not repair
    # it implicitly or silently select a different recipient.
    require(payload["readers"] == readers and payload["senderGroups"] == receiving and payload["workerSettings"] == settings)
    return {"environment": stage, "revision": revision, "draftId": draft_id, "sender": sender,
            "readers": readers, "senderGroups": receiving, "workerSettings": settings,
            "sourceCount": len(sources), "routeCount": len(routes)}


def public_summary(value):
    return {"environment": value["environment"], "revision": value["revision"], "state": "PreparedBindingsVerified",
            "sourceCount": value["sourceCount"], "routeCount": value["routeCount"], "readerCount": len(value["readers"]),
            "destinationCount": len(value["senderGroups"]), "runtimeStarted": False, "activated": False}
