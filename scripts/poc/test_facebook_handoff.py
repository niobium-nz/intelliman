"""No provider calls or credentials. Exercise the temporary handoff and event comparison."""

import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

from PIL import Image

import facebook as fb
import facebook_handoff as handoff
import test_facebook


class PageHandoff(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "sample.json"
        source = test_facebook.PageObservation()
        source.setUp()
        self.responses = source.responses
        image = io.BytesIO()
        Image.new("RGB", (3, 4)).save(image, format="PNG")
        self.png = image.getvalue()

    def test_one_verified_post_without_private_fields_in_report(self):
        self.responses[1]["posts"].insert(0, dict(self.responses[1]["posts"][0], id="visitor", author={"id": "9"}))
        with patch.object(fb, "read", return_value=(self.png, "image/png")) as read:
            report = handoff.capture(self.responses, self.path)
        read.assert_called_once_with("https://cdn.fbcdn.net/one")
        self.assertEqual(report["photos"], [{"type": "image/png", "bytes": len(self.png), "size": (3, 4)}])
        for field in ["original", "fbcdn", "opaque", "123", "one"]:
            self.assertNotIn(field, json.dumps(report))
        sample = json.loads(self.path.read_text())
        self.assertEqual(sample["configuredPageId"], "123")
        self.assertEqual(sample["sample"]["authorId"], "123")
        self.assertEqual(sample["sample"]["text"], "original")
        self.assertNotIn("https://cdn.", self.path.read_text())

        run = str(uuid.uuid4())
        digest = hashlib.sha256(self.png).hexdigest()
        media = {"container": "intelliman-media", "contentType": "image/png", "sha256": digest,
                 "blobName": "poc/" + run.replace("-", "") + "/0-" + digest}
        post = {"sourceId": "123", "providerPostId": "one", "provider": "Facebook", "text": "original",
                "permalink": fb.PAGE + "posts/one", "createdAt": "1970-01-01T00:01:40+00:00",
                "observedAt": "2026-01-01T00:00:00+00:00", "media": [media]}
        data = {"schemaVersion": 1, "jobId": run, "routeId": "test-only", "configurationVersion": "poc-v1",
                "destinations": [{"destinationId": "no-send"}], "post": post}
        event = {"id": "transport", "specversion": "1.0", "type": "com.dapr.event.sent",
                 "source": "intelliman-edge-test", "pubsubname": "intelliman-edge-test-bus",
                 "topic": "dispatchpostcommand", "data": data}
        valid = [["entry", ["other", "value", "data", json.dumps(event)]]]
        handoff.verify(valid, self.path, run)
        for change in ({"bytes": "raw"}, {"text": "changed"}, {"media": [dict(media, sha256="wrong")]}):
            bad = copy.deepcopy(event)
            bad["data"]["post"].update(change)
            with self.assertRaises(ValueError):
                handoff.verify([["entry", ["data", json.dumps(bad)]]], self.path, run)
        for bad in [[], valid + valid, [["entry", ["data", "{}"]]]]:
            with self.assertRaises((ValueError, KeyError)):
                handoff.verify(bad, self.path, run)

    def test_missing_caption_fails_before_media_download(self):
        self.responses[1]["posts"][0]["text"] = ""
        with patch.object(fb, "read") as read, self.assertRaises(ValueError):
            handoff.capture(self.responses, self.path)
        read.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_empty_service_key_fails_before_request(self):
        with patch.dict(fb.os.environ, {"SCRAPECREATORS_API_KEY": ""}), patch.object(fb, "read") as read:
            with self.assertRaises(ValueError):
                list(fb.live())
        read.assert_not_called()
