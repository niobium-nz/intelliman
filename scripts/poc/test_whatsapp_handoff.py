"""Offline F08 checks with fictitious values only."""

import base64
from copy import deepcopy
import hashlib
import json
import unittest
from uuid import uuid4

from whatsapp_handoff import check_pair, verify

PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"


def fixture():
    group = "10000-20000@g.us"
    text = dict(photo=None, text="F08 text", groupId=group, fromMe=False, messageId="text-1", timestamp=1700000000)
    photo = dict(text, messageId="image-2", text="F08 caption", photo=dict(contentType="image/png", bytes=PNG))
    return dict(groupId=group, text=text, photo=photo)


class ReaderTest(unittest.TestCase):
    def test_pair_checks_fields_author_and_image(self):
        check_pair(fixture())
        for change in (dict(fromMe=True), dict(fromMe=None), dict(groupId="200@g.us"), dict(text=" "),
                       dict(participant="extra"), dict(messageId="text-1"), dict(timestamp=0),
                       dict(photo=dict(contentType="image/jpeg", bytes=PNG)),
                       dict(photo=dict(contentType="image/png", bytes="invalid"))):
            pair = fixture()
            pair["photo"].update(change)
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                check_pair(pair)

    def test_two_distinct_jobs_match_exact_contract(self):
        pair = fixture()
        stream = []
        for p in pair["text"], pair["photo"]:
            job = uuid4()
            refs = []
            if p["photo"]:
                digest = hashlib.sha256(base64.b64decode(PNG)).hexdigest()
                refs = [dict(container="intelliman-media", sha256=digest, contentType="image/png",
                             blobName=f"poc/{job.hex}/0-{digest}")]
            post = dict(provider="WhatsApp", sourceId=pair["groupId"], providerPostId=p["messageId"], text=p["text"],
                        createdAt="2023-11-14T22:13:20+00:00", observedAt="2023-11-14T22:13:21+00:00", media=refs)
            command = dict(schemaVersion=1, jobId=str(job), routeId="test-only", configurationVersion="poc-v1",
                           destinations=[dict(destinationId="no-send")], post=post)
            event = dict(id=str(uuid4()), specversion="1.0", type="com.dapr.event.sent", topic="dispatchpostcommand",
                         source="intelliman-edge-test", pubsubname="intelliman-edge-test-bus", data=command)
            stream.append(("-", ["data", json.dumps(event)]))
        verify(stream, pair, str(job))
        damaged = deepcopy(stream)
        damaged[1][1][1] = damaged[1][1][1].replace("no-send", "other")
        for invalid in (stream[:1], stream + stream, stream[::-1], damaged):
            with self.assertRaises(ValueError):
                verify(invalid, pair, str(job))


if __name__ == "__main__":
    print(json.dumps(fixture()))
