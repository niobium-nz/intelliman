"""F08. Check the two incoming messages and the exact serialized no-send commands."""

import base64
from datetime import UTC, datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
from uuid import UUID
import warnings


def check_pair(pair):
    from PIL import Image

    first, second = pair["text"], pair["photo"]
    if (set(pair) != {"groupId", "text", "photo"} or not re.fullmatch(r"[0-9]+(-[0-9]+)?@g\.us", pair["groupId"])
            or first["photo"] is not None or first["messageId"] == second["messageId"]):
        raise ValueError("pair")
    for item in first, second:
        if (set(item) != {"groupId", "messageId", "fromMe", "timestamp", "text", "photo"}
                or item["groupId"] != pair["groupId"] or item["fromMe"] is not False
                or not item["messageId"].strip() or not item["text"].strip()
                or type(item["timestamp"]) is not int or item["timestamp"] <= 0):
            raise ValueError("incoming message")
    photo = second["photo"]
    data = base64.b64decode(photo["bytes"], validate=True)
    if set(photo) != {"contentType", "bytes"} or not 0 < len(data) <= 8 * 1024 * 1024:
        raise ValueError("image")
    with Image.open(io.BytesIO(data), formats=["JPEG", "PNG"]) as decoded:
        if Image.MIME[decoded.format] != photo["contentType"] or decoded.width * decoded.height > 20_000_000:
            raise ValueError("type or dimensions")
        decoded.load()


def verify(stream, pair, run):
    seen = set()
    for (_, fields), item in zip(stream, (pair["text"], pair["photo"]), strict=True):
        raw, = [v for k, v in zip(fields[::2], fields[1::2], strict=True) if k == "data"]
        event = json.loads(raw)
        job = event["data"]["jobId"]
        observed = event["data"]["post"]["observedAt"]
        media = []
        if photo := item["photo"]:
            if job != run:
                raise ValueError("photo run")
            digest = hashlib.sha256(base64.b64decode(photo["bytes"], validate=True)).hexdigest()
            media.append({"container": "intelliman-media", "blobName": f"poc/{UUID(job).hex}/0-{digest}",
                          "contentType": photo["contentType"], "sha256": digest})
        expected = {
            "schemaVersion": 1, "jobId": job, "routeId": "test-only", "configurationVersion": "poc-v1",
            "destinations": [{"destinationId": "no-send"}],
            "post": {"provider": "WhatsApp", "sourceId": item["groupId"], "providerPostId": item["messageId"],
                     "text": item["text"], "media": media,
                     "createdAt": datetime.fromtimestamp(item["timestamp"], UTC).isoformat(), "observedAt": observed}}
        if not (UUID(job).int and datetime.fromisoformat(observed).tzinfo and event.get("specversion") == "1.0"
                and event.get("topic") == "dispatchpostcommand" and event.get("source") == "intelliman-edge-test"
                and event.get("pubsubname") == "intelliman-edge-test-bus" and event.get("type") == "com.dapr.event.sent"
                and event.get("id") and event["data"] == expected):
            raise ValueError("event")
        seen.update((event["id"], job))
    if len(seen) != 4:
        raise ValueError("event identity")


if __name__ == "__main__":
    try:
        warnings.simplefilter("error")
        mode, directory, run_id = sys.argv[1:]
        folder = Path(directory)
        if folder.resolve().parent != Path("/dev/shm") or folder.stat().st_mode & 0o077:
            raise ValueError("private directory")
        path = folder / "pair.json"
        if mode == "capture":
            os.umask(0o077)
            limit = 12 * 1024 * 1024
            raw = sys.stdin.buffer.read(limit + 1)
            if len(raw) > limit:
                raise ValueError("oversize")
            sample = json.loads(raw)
            check_pair(sample)
            with path.open("x", encoding="utf-8") as out:
                json.dump(sample, out)
        elif mode == "verify":
            verify(json.load(sys.stdin), json.loads(path.read_text(encoding="utf-8")), run_id)
            print("PASS text and captioned image, verified Blob and two no-send CloudEvents.")
        else:
            raise ValueError("mode")
    except Exception as error:
        sys.exit("F08 incomplete (" + type(error).__name__ + ").")
