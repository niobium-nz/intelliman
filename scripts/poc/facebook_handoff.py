"""One bounded F07 public Page observation or its isolated CloudEvent check."""

import base64
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import sys
import warnings
from urllib.error import HTTPError

import facebook


def capture(responses, path):
    def select(page_id, post, urls):
        photos, checked = [], []
        total = 0
        for url in urls:
            info, data = facebook.decode_image(url)
            total += len(data)
            if total > 16 * 1024 * 1024:
                raise ValueError("oversize sample")
            checked.append(info)
            photos.append({"contentType": info["type"], "bytes": base64.b64encode(data).decode("ascii")})
        sample = {"pageId": page_id, "authorId": post["author"]["id"], "postId": post["id"],
                  "text": post["text"], "publishTime": post["publishTime"],
                  "permalink": post["url"], "photos": photos}
        with path.open("x", encoding="utf-8") as out:
            json.dump({"configuredPageId": page_id, "sample": sample}, out)
        return checked

    return facebook.observe(responses, capture=select)


def verify(stream, path, run):
    # Compare the exact business payload in memory. Never print either side of a mismatch.
    sample = json.loads(path.read_text(encoding="utf-8"))["sample"]
    media = []
    for index, photo in enumerate(sample["photos"]):
        digest = hashlib.sha256(base64.b64decode(photo["bytes"], validate=True)).hexdigest()
        media.append({"container": "intelliman-media", "blobName": f"poc/{run.replace('-', '')}/{index}-{digest}",
                      "contentType": photo["contentType"], "sha256": digest})
    (_, fields), = stream
    raw, = [value for key, value in zip(fields[::2], fields[1::2], strict=True) if key == "data"]
    event = json.loads(raw)
    observed = event["data"]["post"]["observedAt"]
    expected = {
        "schemaVersion": 1, "jobId": run, "routeId": "test-only", "configurationVersion": "poc-v1",
        "destinations": [{"destinationId": "no-send"}],
        "post": {"provider": "Facebook", "sourceId": sample["pageId"], "providerPostId": sample["postId"],
                 "text": sample["text"], "permalink": sample["permalink"], "media": media,
                 "createdAt": datetime.fromtimestamp(sample["publishTime"], UTC).isoformat(), "observedAt": observed}}
    if not (media and datetime.fromisoformat(observed).tzinfo and event.get("specversion") == "1.0"
            and event.get("topic") == "dispatchpostcommand" and event.get("source") == "intelliman-edge-test"
            and event.get("pubsubname") == "intelliman-edge-test-bus" and event.get("type") == "com.dapr.event.sent"
            and event.get("id") and event["id"] != run and event["data"] == expected):
        raise ValueError("unexpected event")


def live_responses():
    for number, response in enumerate(facebook.live(), start=1):
        print(f"Provider response {number}/4 received.", flush=True)
        yield response


if __name__ == "__main__":
    warnings.simplefilter("error")
    try:
        mode, directory, run_id = sys.argv[1:]
        folder = Path(directory)
        if folder.resolve().parent != Path("/dev/shm") or folder.stat().st_mode & 0o077:
            raise ValueError("private tmpfs directory required")
        sample_file = folder / "sample.json"
        if mode == "capture":
            os.umask(0o077)
            print(json.dumps(capture(live_responses(), sample_file)))
        elif mode == "verify":
            verify(json.load(sys.stdin), sample_file, run_id)
            print("PASS one Page-authored captioned post, verified media references and one no-send CloudEvent.")
        else:
            raise ValueError("mode")
    except HTTPError as error:
        sys.exit(f"F07 incomplete (HTTP {int(error.code)}).")
    except Exception as error:
        # Parse errors can include the query string or user content.
        sys.exit("F07 incomplete (" + type(error).__name__ + ").")
