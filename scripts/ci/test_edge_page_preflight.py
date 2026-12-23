"""Verify that the standalone provider preflight carries no Azure or delivery access."""
import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


p = Path(__file__).resolve().parents[1] / "direct" / "edge" / "check_page_preflight.py"
spec = importlib.util.spec_from_file_location("check_page_preflight", p)
source = importlib.util.module_from_spec(spec)
spec.loader.exec_module(source)


class PagePreflightTests(unittest.TestCase):
    def test_only_provider_secret_and_read_only_pinned_assembly_are_supplied(self):
        token = {"captionSha256": "a"*64, "photoSha256": "b"*64, "contentType": "image/jpeg"}

        def invoked(argv, *, input, capture_output, timeout):
            rendered = " ".join(map(str, argv))
            self.assertEqual(input, b"private criteria")
            self.assertTrue(capture_output)
            self.assertEqual(timeout, 100)
            self.assertEqual(argv[-2:], ("TEST", "page-preflight"))
            self.assertIn("--read-only", argv)
            self.assertIn("--http-proxy=false", argv)
            self.assertIn("intelliman-edge-test-pages-key", rendered)
            self.assertEqual(rendered.count("--secret="), 1)
            for unwanted in ("AZURE_", "DAPR_", "/app/.sessions", "destination", "storage-client", "/token"):
                self.assertNotIn(unwanted, rendered)
            self.assertIn("/app/Intelliman.EdgeStorageCheck.dll:ro", rendered)
            return SimpleNamespace(returncode=0, stdout=json.dumps(token).encode())

        with (patch.object(source.storage, "verified_assembly", return_value=b"fixture"),
              patch.object(source.edge, "release", return_value=("pinned", "verified")),
              patch.object(source.edge, "check_local_image") as checked,
              patch.object(source.edge, "podman") as podman,
              patch.object(source.subprocess, "run", side_effect=invoked)):
            self.assertEqual(source.run(["local digest"], io.BytesIO(b"private criteria")), 0)
            checked.assert_called_once_with("pinned", "verified", trial=True)
            podman.assert_called_once_with("secret", "exists", "intelliman-edge-test-pages-key")

    def test_lurk_preflight_loads_only_lurk_credential_and_no_azure_access(self):
        command = source.command(Path("/tmp/dll"), "pinned", "LurkApiPublic")
        rendered = " ".join(command)
        self.assertIn("intelliman-edge-test-lurk-pages-key,type=env,target=LURKAPI_API_KEY", rendered)
        self.assertIn("INTELLIMAN_PAGE_PREFLIGHT_BACKEND=LurkApiPublic", rendered)
        self.assertEqual(rendered.count("--secret="), 1)
        for unwanted in ("SCRAPECREATORS_API_KEY", "AZURE_", "DAPR_", "destination", "/app/.sessions"):
            self.assertNotIn(unwanted, rendered)

    def test_unexpected_content_never_echoes_a_value(self):
        for result in (b"<unexpected>", b'{"captionSha256":"a","url":"sensitive"}',
                       json.dumps({"captionSha256":"a"*64,"photoSha256":"b"*64,
                                   "contentType":"unexpected"}).encode()):
            with self.assertRaises(ValueError):
                source.checked_output(result)
