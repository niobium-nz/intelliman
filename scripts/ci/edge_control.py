"""Private outbound-only native Edge health mailbox (#176).

The public repo never runs jobs on the shared native host. A protected Azure
workflow conditionally writes one bounded inspect request into the existing
same-stage private handoff container. The owner-local controller reads only
that pointer and writes its aggregate receipt into a separately scoped
receipt container. No arbitrary command, shell, host path or payload is
accepted. Future lifecycle operations are not enabled by this module.
"""
from datetime import datetime, timezone, timedelta
from email.utils import formatdate
import hashlib
import http.client
import json
import re

from edge_handoff import compact
from prepared_routing import require, unique

REQUEST = "/routing-edge-handoffs/control/health-current.json"
RECEIPTS = "/edge-control-receipts/health/"
TTL = 15 * 60
MAX = 16 * 1024
NUMBER = re.compile(r"[1-9][0-9]{0,17}")
SHA = re.compile(r"[a-f0-9]{40}")
ID = re.compile(r"h-[a-f0-9]{64}")


def utc_stamp(value):
    require(isinstance(value, datetime) and value.utcoffset() == timedelta(0))
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat(timespec="seconds").replace("+00:00", "Z")


def stamp(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value))
    result = datetime.fromisoformat(value[:-1] + "+00:00")
    require(utc_stamp(result) == value)
    return result


def object_bytes(body):
    require(isinstance(body, bytes) and 0 < len(body) <= MAX)
    value = json.loads(body, object_pairs_hook=unique)
    require(isinstance(value, dict) and compact(value) == body)
    return value


def request_id(data):
    return "h-" + hashlib.sha256(b"intelliman/native-health/v1\n" + compact(data)).hexdigest()


def make_request(stage, run_id, source, now):
    require(stage in ("TEST", "PROD") and isinstance(run_id, str) and NUMBER.fullmatch(run_id)
            and isinstance(source, str) and SHA.fullmatch(source))
    value = {"schema": 1, "environment": stage, "operation": "inspect", "run": run_id,
             "source": source, "createdUtc": utc_stamp(now), "expiresUtc": utc_stamp(now + timedelta(seconds=TTL))}
    return compact({**value, "requestId": request_id(value)})


def read_request(body, stage, now=None):
    value = object_bytes(body)
    require(set(value) == {"schema", "environment", "operation", "run", "source", "createdUtc", "expiresUtc", "requestId"}
            and type(value["schema"]) is int and value["schema"] == 1 and value["environment"] == stage
            and stage in ("TEST", "PROD") and value["operation"] == "inspect"
            and isinstance(value["run"], str) and NUMBER.fullmatch(value["run"])
            and isinstance(value["source"], str) and SHA.fullmatch(value["source"]))
    created, expires = stamp(value["createdUtc"]), stamp(value["expiresUtc"])
    require((expires - created).total_seconds() == TTL and value["requestId"] == request_id(
        {k: v for k, v in value.items() if k != "requestId"}))
    if now is not None:
        require(isinstance(now, datetime) and now.utcoffset() == timedelta(0)
                and created <= now + timedelta(seconds=30) and now < expires)
    return value


COUNTS = ("graphFreeBytes", "memoryFreeBytes", "observedOwnPods", "observedRunningPods",
          "unconfirmedOwnPods", "additionalPodCount")


def checked_health(health, stage):
    require(isinstance(health, dict) and set(health) == set(COUNTS) |
            {"environment", "engineVerified", "readOnly", "providerContact", "mutations", "allOwnedPodsStopped"}
            and health["environment"] == stage and health["engineVerified"] is True and health["readOnly"] is True
            and health["providerContact"] is False and type(health["mutations"]) is int and health["mutations"] == 0
            and all(type(health[k]) is int and health[k] >= 0 for k in COUNTS)
            and health["observedRunningPods"] + health["unconfirmedOwnPods"] <= health["observedOwnPods"]
            and health["allOwnedPodsStopped"] is (health["observedRunningPods"] == 0 and health["unconfirmedOwnPods"] == 0))
    return health


def checked_controller(controller, stage):
    require(stage == "TEST" and isinstance(controller,dict)
            and set(controller)=={"source","manifestSha256","filesVerified"}
            and isinstance(controller["source"],str) and SHA.fullmatch(controller["source"])
            and isinstance(controller["manifestSha256"],str) and re.fullmatch(r"[a-f0-9]{64}",controller["manifestSha256"])
            and type(controller["filesVerified"]) is int and 1<=controller["filesVerified"]<=100)
    return controller


def make_receipt(request, health, observed, controller=None):
    stage = request["environment"]
    read_request(compact(request), stage, observed)
    result={"schema": 1, "environment": stage, "requestId": request["requestId"], "run": request["run"],
            "source": request["source"], "observedUtc": utc_stamp(observed),
            "health": checked_health(health, stage)}
    if controller is not None:
        result["schema"]=2
        result["controller"]=checked_controller(controller,stage)
    return compact(result)


def read_receipt(body, request):
    value = object_bytes(body)
    stage = request["environment"]
    fields={"schema", "environment", "requestId", "run", "source", "observedUtc", "health"}
    schema=value.get("schema")
    require(type(schema) is int and schema in (1,2) and set(value)==fields|({"controller"} if schema==2 else set())
            and all(value[k] == request[k] for k in ("environment", "requestId", "run", "source")))
    read_request(compact(request), stage, stamp(value["observedUtc"]))
    checked_health(value["health"], stage)
    if schema==2:checked_controller(value["controller"],stage)
    return value


class Mailbox:
    """Fixed, private Azure Blob paths with bounded body and conditional writes."""
    def __init__(self, stage, token, connect=http.client.HTTPSConnection):
        require(stage in ("TEST", "PROD") and isinstance(token, str) and bool(token))
        self.stage, self.token, self.connect = stage, token, connect
        self.host = "intellimanstd" + stage.lower() + ".blob.core.windows.net"

    def headers(self):
        return {"Authorization": "Bearer " + self.token, "x-ms-version": "2021-12-02",
                "x-ms-date": formatdate(usegmt=True)}

    def get_blob(self, path):
        connection = self.connect(self.host, timeout=20)
        try:
            connection.request("GET", path, headers=self.headers())
            with connection.getresponse() as response:
                if response.status == 404 and response.getheader("x-ms-error-code") == "BlobNotFound":
                    return None
                require(response.status == 200)
                etag, body = response.getheader("ETag"), response.read(MAX + 1)
                require(isinstance(etag, str) and re.fullmatch(r'"[A-Za-z0-9]+"', etag)
                        and 0 < len(body) <= MAX)
                return body, etag
        finally:
            connection.close()

    def get_request(self):
        return self.get_blob(REQUEST)

    def receipt_path(self, request):
        value = request["requestId"]
        require(isinstance(value, str) and ID.fullmatch(value))
        return RECEIPTS + value + ".json"

    def get_receipt(self, request):
        result = self.get_blob(self.receipt_path(request))
        return None if result is None else result[0]

    def put_blob(self, path, body, old_etag):
        object_bytes(body)
        require(old_etag is None or isinstance(old_etag, str) and re.fullmatch(r'"[A-Za-z0-9]+"', old_etag))
        condition = {"If-None-Match": "*"} if old_etag is None else {"If-Match": old_etag}
        headers = {**self.headers(), **condition, "x-ms-blob-type": "BlockBlob",
                   "Content-Type": "application/json", "Content-Length": str(len(body))}
        connection = self.connect(self.host, timeout=20)
        try:
            connection.request("PUT", path, body=body, headers=headers)
            with connection.getresponse() as response:
                require(response.status in (201, 409, 412))
                # The isolated fixture also checks the accepted version. Existing
                # mailbox callers still qualify their own independent readback.
                return response.status, response.getheader("ETag") if response.status == 201 else None
        finally:
            connection.close()

    def publish(self, body, now):
        wanted = read_request(body, self.stage, now)
        previous = self.get_request()
        old_etag = None
        if previous:
            prior_body, old_etag = previous
            if prior_body == body:
                return wanted
            prior = read_request(prior_body, self.stage)
            old_receipt = self.get_receipt(prior)
            # Never steal an unexpired request window or blindly overwrite
            # unknown/unfinished command state.
            if old_receipt is not None:
                read_receipt(old_receipt, prior)
            else:
                require(stamp(prior["expiresUtc"]) <= now)
        try:
            self.put_blob(REQUEST, body, old_etag)
        except InterruptedError:
            raise
        except (OSError, http.client.HTTPException):
            pass
        after = self.get_request()
        require(after is not None and after[0] == body)
        return wanted

    def observe_once(self, request, health, observed, controller=None):
        previous = self.get_receipt(request)
        if previous is not None:
            return read_receipt(previous, request)
        body = make_receipt(request, health, observed, controller)
        try:
            self.put_blob(self.receipt_path(request), body, None)
        except InterruptedError:
            raise
        except (OSError, http.client.HTTPException):
            pass
        after = self.get_receipt(request)
        require(after == body)
        return read_receipt(after, request)
