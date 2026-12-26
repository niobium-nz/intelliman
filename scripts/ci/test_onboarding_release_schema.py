import base64
import copy
import hashlib
import unittest

from pathlib import Path
from onboarding_release_schema import (source_schema, configuration_prefix,
    COMMON, LEGACY, MARKER, DIRECTORY, PREFIX, LEGACY_CUTOFF, CANONICAL_MARKER)

SOURCE = "a" * 40
DIRECTORY_PATH = f"contents/{DIRECTORY}?ref={SOURCE}"
MARKER_PATH = f"contents/{MARKER}?ref={SOURCE}"
HISTORY_PATH = f"compare/{SOURCE}...{LEGACY_CUTOFF}?per_page=1&page=2"


def marker(data=b'{"schema":"common-v2"}\n'):
    digest = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
    entry = {"name": MARKER.split('/')[-1], "path": MARKER, "type": "file", "sha": digest, "size": len(data)}
    return entry, {**entry, "content": base64.b64encode(data).decode(), "encoding": "base64"}


def fixture(common=True, body=None):
    anchor = {"name":"check_image.sh", "path":DIRECTORY+"/check_image.sh", "type":"file", "sha":"b"*40}
    entry, file = marker() if body is None else marker(body)
    return {DIRECTORY_PATH: [anchor, entry] if common else [anchor], MARKER_PATH:file,
            HISTORY_PATH:{"base_commit":{"sha":SOURCE},"merge_base_commit":{"sha":SOURCE},"status":"ahead","behind_by":0}}


class SchemaSourceTests(unittest.TestCase):
    def test_exact_historical_source_without_marker_and_new_with_marker(self):
        for common in (False, True):
            calls=[]; responses=fixture(common)
            def fetch(path):
                calls.append(path)
                return responses[path]
            self.assertEqual(COMMON if common else LEGACY, source_schema(SOURCE, fetch))
            self.assertEqual([DIRECTORY_PATH, MARKER_PATH] if common else [DIRECTORY_PATH,HISTORY_PATH], calls)

    def test_source_not_branch_and_errors_never_infer_legacy(self):
        for bad in ("main", "a"*39, None):
            with self.assertRaises(ValueError): source_schema(bad, self.fail)
        for directory in (None, {}, [], [fixture()[DIRECTORY_PATH][1]], fixture()[DIRECTORY_PATH]*500):
            with self.assertRaises(ValueError): source_schema(SOURCE, lambda _: directory)
        with self.assertRaises(RuntimeError): source_schema(SOURCE, lambda _: (_ for _ in ()).throw(RuntimeError("read failed")))

    def test_actual_checked_source_contains_the_required_canonical_marker(self):
        self.assertEqual(CANONICAL_MARKER,Path(__file__).with_name("onboarding-runtime-schema.json").read_bytes())

    def test_absent_marker_requires_proven_legacy_lineage(self):
        for changed in ({"status":"behind","behind_by":10},{"status":"diverged","behind_by":1},
                        {"base_commit":{"sha":"c"*40}},{"merge_base_commit":{"sha":"c"*40}},{"behind_by":False}):
            responses=fixture(False);responses[HISTORY_PATH].update(changed)
            with self.assertRaises(ValueError):
                source_schema(SOURCE,responses.__getitem__)
        responses=fixture(False);responses.pop(HISTORY_PATH)
        with self.assertRaises(KeyError):source_schema(SOURCE,responses.__getitem__)

    def test_marker_bytes_schema_and_exact_git_blob_are_bound(self):
        for body in (b'{"schema":"common-v3"}\n', b'{"schema":"common-v2","schema":"common-v2"}\n',
                     b'{"schema":"common-v2"}', b'{"schema":"common-v2","other":"flag"}\n'):
            with self.assertRaises(ValueError): source_schema(SOURCE, fixture(body=body).__getitem__)
        for field,value in (("sha","c"*40),("type","symlink"),("size",2),("content","@@@"),("path","elsewhere.json")):
            responses=fixture();responses[MARKER_PATH][field]=value
            with self.assertRaises(ValueError):source_schema(SOURCE,responses.__getitem__)
        responses=fixture();responses[DIRECTORY_PATH].append(copy.copy(responses[DIRECTORY_PATH][1]))
        with self.assertRaises(ValueError): source_schema(SOURCE,responses.__getitem__)

    def test_only_common_schema_removes_deployment_name_from_prefix(self):
        for scope in ("TEST","PROD"):
            self.assertEqual(PREFIX,configuration_prefix(COMMON,scope))
            self.assertEqual(PREFIX+scope.title()+"__",configuration_prefix(LEGACY,scope))
        for unknown in (None,"latest","common-v3"):
            with self.assertRaises(ValueError):configuration_prefix(unknown,"TEST")


if __name__ == '__main__': unittest.main()
