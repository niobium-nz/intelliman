"""Offline regression tests for the bounded IM-103 observation."""

import copy
import io
import json
import os
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from PIL import Image

import facebook as fb


class PageObservation(unittest.TestCase):
    def setUp(self):
        self.profile = dict(success=True, id="123", url=fb.PAGE, isBusinessPageActive=True,
                            adLibrary={"pageId": "456"})
        self.post = dict(id="one", text="original", author={"id": "123"}, publishTime=100,
                         url=fb.PAGE + "posts/one", image="https://cdn.fbcdn.net/one", videoDetails={})
        self.first = dict(success=True, posts=[self.post], cursor="opaque +/=")
        self.second = dict(success=True, posts=[dict(self.post, id="two", image=None)])
        self.responses = [self.profile, self.first, self.second, copy.deepcopy(self.first)]

    def test_filters_by_profile_id_before_fetching_any_images(self):
        self.first["posts"].extend([
            dict(self.post, author=None, image="unknown"),
            dict(self.post, author={"id": "456"}, image="wrong"),
        ])
        result = fb.observe(self.responses, lambda url: url)
        self.assertEqual(result["matched_per_read"], [1, 1, 1])
        self.assertEqual(result["photos"], [self.post["image"]])
        self.assertEqual(result["distinct_posts"], 2)

    def test_ambiguous_and_preview_images_are_excluded(self):
        for post in (dict(self.post, videoDetails={"sdUrl": "video"}, images=["preview"]),
                     dict(self.post, link_attachment={"url": "link"})):
            self.assertEqual(fb.photos(post), [])
        self.assertEqual(fb.photos(dict(self.post, images=["a", "b", "a"])), ["a", "b"])

    def test_wrong_page_or_access_failure_cannot_pass(self):
        for change in (dict(url="https://www.facebook.com/elsewhere"), dict(isPrivate=True),
                       dict(isBusinessPageActive=False), dict(success=False), dict(id="")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                fb.identity(dict(self.profile, **change))

    def test_requires_fresh_continuation_and_repeated_identity(self):
        for idx, change in [(1, dict(cursor="")), (2, dict(cursor=self.first["cursor"])),
                            (2, self.first), (3, self.second), (2, dict(success=False))]:
            responses = copy.deepcopy(self.responses)
            responses[idx].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                fb.observe(responses, self.fail)

    @patch.dict(os.environ, {"SCRAPECREATORS_API_KEY": "fake"})
    def test_four_reads_follow_cursor_and_keep_credentials_off_media(self):
        image = io.BytesIO()
        Image.new("RGB", (2, 3)).save(image, format="JPEG")
        replies = [(json.dumps(page).encode(), "application/json") for page in self.responses]
        with patch.object(fb, "read", side_effect=replies + [(image.getvalue(), "image/jpeg")]) as read:
            result = fb.observe(fb.live())
        self.assertEqual(result["photos"][0]["size"], (2, 3))
        for call in read.call_args_list[:4]:
            self.assertEqual(urlsplit(call.args[0]).netloc, "api.scrapecreators.com")
            self.assertEqual(call.args[1], {"x-api-key": "fake"})
        query = parse_qs(urlsplit(read.call_args_list[2].args[0]).query)
        self.assertEqual(query, {"pageId": ["123"], "cursor": ["opaque +/="]})
        self.assertEqual(read.call_args_list[-1].args, (self.post["image"],))
        self.assertNotIn("original", json.dumps(result))
        self.assertNotIn("https", json.dumps(result))

    def test_reject_foreign_hosts_and_non_images(self):
        with patch.object(fb, "read", return_value=(b"bad", "image/jpeg")) as read:
            for url in ("https://cdn.fbcdn.net.example.org/", "https://cdn.fbcdn.net@localhost/",
                        "http://cdn.fbcdn.net/one", "file:///tmp/image"):
                with self.assertRaises(ValueError):
                    fb.check_image(url)
            read.assert_not_called()
            with self.assertRaises(OSError):
                fb.check_image(self.post["image"])
