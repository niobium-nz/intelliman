"""File-backed inactive candidates. No engine, private store or provider."""
from datetime import timedelta
import fcntl
import importlib.util
from itertools import permutations
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from edge_control import MAX, utc_stamp
from edge_handoff import MAX_PROFILE_BYTES, compact
from native_routing_stage_request import make_request, profile_plan, read_request
import native_routing_stage_journal as journal
from native_routing_stage_settings import SETTINGS, inspect, materialize
from test_edge_control import health
from test_native_routing_stage_request import fixture, NOW
from test_prepared_routing import Fixture

SCRIPT = Path(__file__).resolve().parents[1] / "direct" / "edge" / "stage_edge.py"
SPEC = importlib.util.spec_from_file_location("stage_edge", SCRIPT)
edge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(edge)

MATCH = {"settingsMatch": True, "nativeStagingVerified": False, "activation": False}
LATER = NOW + timedelta(hours=1)


def inputs(stage="TEST", kind="pages", backend="ScrapeCreatorsPublic", run="456"):
    bundle, context, receipt = fixture(stage, kind, backend=backend)
    payload = make_request(receipt, context, bundle, run, "b" * 40, NOW)
    request = read_request(payload, stage, NOW)
    prefix = "intelliman-edge-" + stage.lower() + "-"
    if kind == "pages":
        names = [prefix + edge.PAGE_CREDENTIALS[backend][0]]
    else:
        # The existing stage_edge.stage checks these watcher names in this order.
        names = [prefix + item for item in ("reader-key", "reader-key-hash", "reader-hook", "reader-operator")]
    observation = {
        "requestId": request["requestId"], "observedUtc": utc_stamp(NOW),
        "health": dict(health(stage), observedOwnPods=0, graphFreeBytes=13_000_000_000),
        "secretNames": names, "readerVolume": prefix + "reader-auth" if kind == "reader" else None,
        "readerBinding": Fixture(stage).reader if kind == "reader" else None,
    }
    return payload, bundle, stage, compact(observation)


def settings_path(root, args):
    return root / read_request(args[0], args[2])["requestId"] / SETTINGS


class NativeSettingsTests(unittest.TestCase):
    def slot(self):
        return Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def refuse(self, action, *args):
        with self.assertRaisesRegex(ValueError, "^Private Edge candidate unconfirmed. Hold for inspection.$"):
            action(*args)

    def test_exact_private_files_feed_existing_staging_parser_and_never_complete(self):
        for stage in ("TEST", "PROD"):
            for kind, backend in (("pages", "ScrapeCreatorsPublic"), ("pages", "LurkApiPublic"), ("reader", None)):
                with self.subTest(stage=stage, kind=kind, backend=backend):
                    root = self.slot()
                    args = inputs(stage, kind, backend)
                    request = read_request(args[0], stage)
                    plan = profile_plan(request, args[1], stage, NOW)
                    self.assertEqual(MATCH, materialize(root, *args, lambda: NOW))
                    path = settings_path(root, args)
                    intent, terminal = journal.names(request)
                    self.assertEqual({intent, request["requestId"]}, {p.name for p in root.iterdir()})
                    self.assertEqual([path], list(path.parent.iterdir()))
                    self.assertEqual(0o700, stat.S_IMODE(path.parent.stat().st_mode))
                    for item in (root / intent, path):
                        info = item.stat()
                        self.assertEqual((os.getuid(), 0o600, 1), (info.st_uid, stat.S_IMODE(info.st_mode), info.st_nlink))
                    raw = path.read_bytes()
                    self.assertEqual(plan["settings"], raw)
                    for field in (b"accountFingerprint", b"readerBinding", b"destinationGroups", b"100@g.us",
                                  b"secretNames", b"routingReferences", b"pages-key"):
                        self.assertNotIn(field, raw)
                    # Supply the actual staged bytes at the existing parser's
                    # in-memory report boundary. Never invoke the engine.
                    pod = "intelliman-edge-" + stage.lower()
                    name = pod + "-settings"
                    identifier = "a" * 25
                    report = [{"Spec": {"Name": name}, "ID": identifier, "SecretData": raw.decode("ascii")}]
                    with patch.dict(os.environ, {"ROUTING_REFERENCES": plan["references"].decode("ascii")}, clear=True), \
                            patch.object(edge, "podman", return_value=json.dumps(report)) as engine:
                        found, provider, trial, features = edge.checked_settings(pod, kind == "pages", kind == "reader")
                        engine.assert_called_once_with("secret", "inspect", "--showsecret", name)
                        self.assertEqual(identifier, found)
                        self.assertEqual(edge.PAGE_CREDENTIALS.get(backend), provider)
                        self.assertIsNone(trial)
                        self.assertFalse(any(features.values()))
                    before = path.stat()
                    self.refuse(materialize, root, *args, lambda: NOW)
                    self.refuse(materialize, root, *inputs(stage, kind, backend, run="457"), lambda: NOW)
                    self.assertEqual(MATCH, inspect(root, *args[:3], LATER))
                    self.assertEqual(before.st_ctime_ns, path.stat().st_ctime_ns)
                    self.assertEqual(raw, path.read_bytes())
                    self.assertFalse((root / terminal).exists())

    def test_reader_secret_inventory_accepts_any_order_but_only_the_exact_unique_names(self):
        for stage in ("TEST", "PROD"):
            payload, bundle, _, observed = inputs(stage, "reader")
            evidence = json.loads(observed)
            names = evidence["secretNames"]
            for order in permutations(names):
                with self.subTest(stage=stage, order=order):
                    root = self.slot()
                    metadata = compact(dict(evidence, secretNames=list(order)))
                    self.assertEqual(MATCH, materialize(root, payload, bundle, stage, metadata, lambda: NOW))
            for invalid in (None, names[0], dict.fromkeys(names), names[:-1], names + ["extra"],
                            names + names[:1], names[:-1] + names[:1], names[:-1] + [False], names[:-1] + [[]]):
                with self.subTest(stage=stage, invalid=invalid):
                    root = self.slot()
                    metadata = compact(dict(evidence, secretNames=invalid))
                    self.refuse(materialize, root, payload, bundle, stage, metadata, lambda: NOW)
                    self.assertEqual([], list(root.iterdir()))

    def test_incomplete_stale_foreign_or_active_observation_never_starts_intent(self):
        for kind in ("pages", "reader"):
            payload, bundle, stage, observed = inputs("PROD", kind)
            changes = [
                lambda v: v.update(requestId="rstage-" + "a" * 64),
                lambda v: v.update(observedUtc=utc_stamp(NOW + timedelta(seconds=1))),
                lambda v: v.update(secretNames=[]),
                lambda v: v["secretNames"].append(v["secretNames"][0]),
                lambda v: v["secretNames"].__setitem__(0, "intelliman-edge-test-pages-key"),
                lambda v: v.update(readerVolume="foreign"),
                lambda v: v.update(unexpected="extra"),
                lambda v: v["health"].update(environment="TEST"),
                lambda v: v["health"].update(graphFreeBytes=journal.MIN_FREE_BYTES - 1),
                lambda v: v["health"].update(observedRunningPods=1, allOwnedPodsStopped=False),
                lambda v: v["health"].update(unconfirmedOwnPods=1, allOwnedPodsStopped=False),
                lambda v: v["health"].update(engineVerified=1),
                lambda v: v["health"].update(observedOwnPods=1),
                lambda v: v["health"].update(observedOwnPods=2),
                lambda v: v["health"].update(graphFreeBytes=2**53),
                lambda v: v["health"].update(memoryFreeBytes=2**53),
                lambda v: v["health"].update(additionalPodCount=1),
                lambda v: v["health"].update(providerContact=True),
            ]
            if kind == "reader":
                changes.extend([lambda v: v.update(readerBinding=None),
                                lambda v: v["readerBinding"].update(slot="im-" + "3" * 32),
                                lambda v: v["readerBinding"].update(accountFingerprint="d" * 64)])
            else:
                changes.extend([lambda v: v.update(readerBinding=Fixture(stage).reader),
                                lambda v: v.update(secretNames=["intelliman-edge-prod-lurk-pages-key"])])
            root = self.slot()
            for index, change in enumerate(changes):
                with self.subTest(kind=kind, change=index):
                    value = json.loads(observed)
                    change(value)
                    self.refuse(materialize, root, payload, bundle, stage, compact(value), lambda: NOW)
                    self.assertEqual([], list(root.iterdir()))
            for args in ((payload, bundle + b" ", stage, observed), (payload, bundle, "TEST", observed),
                         (payload, inputs("TEST", kind)[1], stage, observed), (payload + b" ", bundle, stage, observed)):
                self.refuse(materialize, root, *args, lambda: NOW)
            for at in (LATER, NOW + timedelta(seconds=121)):
                self.refuse(materialize, root, payload, bundle, stage, observed, lambda: at)
            self.refuse(inspect, root, payload, bundle, stage, NOW)
            self.assertEqual([], list(root.iterdir()))

    def test_real_interrupted_or_short_write_leaves_one_partial_candidate_and_no_retry(self):
        for failure in ("interrupted", "short"):
            root, args = self.slot(), inputs()
            request = read_request(args[0], args[2])
            expected = profile_plan(request, args[1], args[2], NOW)["settings"]
            intent, terminal = journal.names(request)
            write = os.write

            def interrupt(fd, raw):
                if raw != expected:
                    return write(fd, raw)
                self.assertTrue((root / intent).is_file())
                count = write(fd, raw[:32])
                os.fsync(fd)
                if failure == "interrupted":
                    raise OSError("fictional interrupted private write")
                return count

            with patch.object(os, "write", side_effect=interrupt):
                self.refuse(materialize, root, *args, lambda: NOW)
            path = settings_path(root, args)
            self.assertEqual(expected[:32], path.read_bytes())
            self.refuse(materialize, root, *args, lambda: NOW)
            self.refuse(inspect, root, *args[:3], LATER)
            self.assertEqual(expected[:32], path.read_bytes())
            self.assertFalse((root / terminal).exists())

    def test_lost_intent_sync_stops_before_candidate_and_empty_slot_is_never_evidence(self):
        root, args = self.slot(), inputs()
        sync = os.fsync

        def lose(fd):
            sync(fd)
            raise OSError("uncertain first file sync")

        with patch.object(os, "fsync", side_effect=lose):
            self.refuse(materialize, root, *args, lambda: NOW)
        name, _ = journal.names(read_request(args[0], args[2]))
        self.assertEqual([root / name], list(root.iterdir()))
        self.refuse(materialize, root, *args, lambda: NOW)
        self.refuse(inspect, root, *args[:3], LATER)
        empty = self.slot()
        self.refuse(inspect, empty, *args[:3], LATER)
        self.assertEqual([], list(empty.iterdir()))

    def test_lost_fsync_response_allows_only_read_only_comparison(self):
        root, args = self.slot(), inputs("PROD", "reader")
        path = settings_path(root, args)
        sync = os.fsync

        def lose(fd):
            sync(fd)
            if path.exists() and os.path.samestat(os.fstat(fd), path.stat()):
                raise OSError("fictional lost fsync response")

        with patch.object(os, "fsync", side_effect=lose):
            self.refuse(materialize, root, *args, lambda: NOW)
        before = path.stat()
        self.refuse(materialize, root, *args, lambda: NOW)
        self.assertEqual(MATCH, inspect(root, *args[:3], LATER))
        self.assertEqual(before.st_ctime_ns, path.stat().st_ctime_ns)
        self.assertEqual(2, len(list(root.iterdir())))

    def test_expiry_after_intent_holds_without_settings_or_second_attempt(self):
        root, args = self.slot(), inputs()
        clock = iter([NOW, NOW, LATER])
        self.refuse(materialize, root, *args, lambda: next(clock))
        self.refuse(materialize, root, *args, lambda: NOW)
        self.refuse(inspect, root, *args[:3], LATER)
        self.assertFalse(settings_path(root, args).exists())
        self.assertTrue((root / journal.names(read_request(args[0], args[2]))[0]).is_file())

    def test_unsafe_root_lock_or_unknown_prior_entry_is_untouched(self):
        root, args = self.slot(), inputs()
        with patch.object(os, "geteuid", return_value=0):
            self.refuse(materialize, root, *args, lambda: NOW)
        with journal.root_scope(root) as (_, fd):
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.refuse(materialize, root, *args, lambda: NOW)
        root.chmod(0o750)
        self.refuse(materialize, root, *args, lambda: NOW)
        root.chmod(0o700)
        link = self.slot() / "link"
        link.symlink_to(root, target_is_directory=True)
        self.refuse(materialize, link, *args, lambda: NOW)
        self.assertEqual([], list(root.iterdir()))
        prior = root / "prior"
        prior.write_bytes(b"unchanged")
        self.refuse(materialize, root, *args, lambda: NOW)
        self.assertEqual([prior], list(root.iterdir()))
        self.assertEqual(b"unchanged", prior.read_bytes())

    def test_directory_replacement_between_intent_and_write_never_follows_link(self):
        root, args, foreign = self.slot(), inputs(), self.slot()
        path = settings_path(root, args)
        preserved = self.slot() / "preserved"

        def race():
            if path.parent.is_dir():
                path.parent.rename(preserved)
                path.parent.symlink_to(foreign, target_is_directory=True)
            return NOW

        self.refuse(materialize, root, *args, race)
        self.assertTrue(path.parent.is_symlink())
        self.assertEqual([], list(foreign.iterdir()))
        self.assertEqual([], list(preserved.iterdir()))
        self.refuse(materialize, root, *args, lambda: NOW)

    def test_readback_refuses_unrelated_request_or_changed_private_bundle_after_expiry(self):
        root, args = self.slot(), inputs()
        materialize(root, *args, lambda: NOW)
        original = settings_path(root, args).read_bytes()
        for other in (inputs(run="457"), inputs("PROD"), inputs(kind="reader")):
            self.refuse(inspect, root, *other[:3], LATER)
        self.refuse(inspect, root, args[0], args[1] + b" ", args[2], LATER)
        self.assertEqual(original, settings_path(root, args).read_bytes())
        self.assertEqual(MATCH, inspect(root, *args[:3], LATER))

    def test_inspection_requires_exact_files_and_custody(self):
        args = inputs()
        for change in ("mode", "hardlink", "symlink", "fifo", "directory-link", "extra", "numeric",
                       "trailing", "missing", "expired-intent", "terminal"):
            with self.subTest(change=change):
                root = self.slot()
                materialize(root, *args, lambda: NOW)
                path = settings_path(root, args)
                intent, terminal = journal.names(read_request(args[0], args[2]))
                if change == "mode":
                    path.chmod(0o640)
                elif change == "hardlink":
                    os.link(path, self.slot() / "copy")
                elif change == "symlink":
                    other = self.slot() / "settings"
                    path.rename(other)
                    path.symlink_to(other)
                elif change == "fifo":
                    path.unlink()
                    os.mkfifo(path, 0o600)
                elif change == "directory-link":
                    other = self.slot() / "candidate"
                    path.parent.rename(other)
                    path.parent.symlink_to(other, target_is_directory=True)
                elif change == "extra":
                    (path.parent / "unexpected").touch()
                elif change == "numeric":
                    path.write_bytes(path.read_bytes().replace(b'"Enabled":true', b'"Enabled":1'))
                elif change == "trailing":
                    path.write_bytes(path.read_bytes() + b" ")
                elif change == "missing":
                    path.unlink()
                elif change == "expired-intent":
                    record = json.loads((root / intent).read_bytes())
                    record["intentUtc"] = utc_stamp(LATER)
                    (root / intent).write_bytes(compact(record))
                else:
                    (root / terminal).touch()
                self.refuse(inspect, root, *args[:3], LATER)
                self.refuse(materialize, root, *args, lambda: NOW)

    def test_settings_limit_never_enlarges_journal_or_permits_unbounded_reads(self):
        root = self.slot()
        data = compact({"fixture": "x" * MAX})
        with journal.root_scope(root) as (path, fd):
            journal.create_private_once(path, fd, SETTINGS, data, limit=MAX_PROFILE_BYTES)
            self.assertEqual(data, journal.read_private(fd, SETTINGS, limit=MAX_PROFILE_BYTES))
            with self.assertRaises(ValueError):
                journal.read_local(fd, SETTINGS)
            with self.assertRaises(ValueError):
                journal.create_once(path, fd, "record", json.loads(data))
            with self.assertRaises(ValueError):
                journal.create_private_once(path, fd, "large", b"x" * (MAX_PROFILE_BYTES + 1), limit=MAX_PROFILE_BYTES)
            self.assertEqual([path / SETTINGS], list(path.iterdir()))
