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
from edge_handoff_store import MAX_BUNDLE, Store, key
from test_edge_handoff_reconciliation import FakeConnection, SyntheticResponse
from native_routing_stage_request import make_request, profile_plan, read_request
import native_routing_stage_journal as journal
from native_routing_stage_settings import (SETTINGS, inspect, inspect_from_store, inspect_retained,
                                           materialize, materialize_from_store)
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


def snapshot(root):
    return {p: (p.stat().st_ino, p.stat().st_ctime_ns, p.read_bytes() if p.is_file() else None)
            for p in root.rglob("*")}


def inspection(args, response=None, *, fail=False):
    payload, bundle, stage, _ = args
    request = read_request(payload, stage)
    calls = []
    connection = FakeConnection(response or SyntheticResponse(200, raw=bundle), calls, fail=fail)
    options = dict(request_bytes=payload, stage=stage, clock=lambda: LATER,
                   store=Store(stage, "fictional", lambda host, timeout: connection),
                   approved_id=request["requestId"], release=request["image"],
                   read_until=LATER + timedelta(minutes=1))
    return options, connection, calls


class NativeSettingsTests(unittest.TestCase):
    def slot(self):
        return Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def refuse(self, action, *args):
        with self.assertRaisesRegex(ValueError, "^Private Edge candidate unconfirmed. Hold for inspection.$"):
            action(*args)

    def test_only_selected_storage_path_once_before_private_candidate(self):
        for stage in ("TEST", "PROD"):
            for kind in ("pages", "reader"):
                with self.subTest(stage=stage, kind=kind):
                    root, calls = self.slot(), []
                    args = inputs(stage, kind)
                    payload, bundle, _, observed = args
                    request = read_request(payload, stage)
                    response = SyntheticResponse(200, raw=bundle, headers={"Content-Length": str(len(bundle))})
                    connection = FakeConnection(response, calls)

                    def connect(host, timeout):
                        self.assertEqual("intellimanstd" + stage.lower() + ".blob.core.windows.net", host)
                        self.assertEqual(30, timeout)
                        return connection

                    def submit():
                        return materialize_from_store(root, payload, stage, observed, lambda: NOW,
                            store=Store(stage, "fictional", connect), approved_id=request["requestId"],
                            release=request["image"])

                    self.assertEqual(MATCH, submit())
                    self.assertEqual(profile_plan(request, bundle, stage, NOW)["settings"], settings_path(root, args).read_bytes())
                    self.refuse(submit)
                    self.assertEqual([("GET", key(stage, request["revision"], request["image"]))],
                                     [(method, path) for method, path, _ in calls])
                    self.assertEqual([MAX_BUNDLE + 1], response.reads)
                    self.assertTrue(connection.closed)

    def test_selection_and_health_checked_before_any_read(self):
        payload, bundle, stage, observed = inputs()
        request = read_request(payload, stage)
        for problem in ("id", "release", "stage", "host", "expired", "observation", "occupied"):
            with self.subTest(problem=problem):
                root, calls = self.slot(), []
                connection = FakeConnection(SyntheticResponse(200, raw=bundle), calls)
                store = Store("PROD" if problem == "stage" else stage, "fictional", lambda *a, **kw: connection)
                if problem == "host":
                    store.host = "other.invalid"
                if problem == "occupied":
                    (root / "prior").touch()
                before = list(root.iterdir())
                self.refuse(lambda: materialize_from_store(root, payload, stage,
                    b"{}" if problem == "observation" else observed, lambda: LATER if problem == "expired" else NOW,
                    store=store, approved_id="other" if problem == "id" else request["requestId"],
                    release=request["image"].replace("c" * 64, "d" * 64) if problem == "release" else request["image"]))
                self.assertEqual([], calls)
                self.assertEqual(before, list(root.iterdir()))

    def test_missing_uncertain_or_stale_read_holds_without_intent(self):
        payload, bundle, stage, observed = inputs()
        request = read_request(payload, stage)
        for problem, response in (
                ("disconnect", None),
                ("missing", SyntheticResponse(404, "BlobNotFound")),
                ("partial", SyntheticResponse(206, raw=bundle)),
                ("range", SyntheticResponse(200, raw=bundle, headers={"Content-Range": "bytes 0-9/20"})),
                ("length", SyntheticResponse(200, raw=bundle, headers={"Content-Length": str(len(bundle) + 1)})),
                ("error", SyntheticResponse(200, "BlobNotFound", bundle)),
                ("wrong", SyntheticResponse(200, raw=inputs("PROD")[1])),
                ("oversize", SyntheticResponse(200, raw=b"x" * (MAX_BUNDLE + 1))),
                ("expired", SyntheticResponse(200, raw=bundle))):
            with self.subTest(problem=problem):
                root, calls = self.slot(), []
                connection = FakeConnection(response, calls, fail=response is None)
                store = Store(stage, "fictional", lambda *a, **kw: connection)
                times = iter((NOW, LATER if problem == "expired" else NOW))
                self.refuse(lambda: materialize_from_store(root, payload, stage, observed, times.__next__,
                    store=store, approved_id=request["requestId"], release=request["image"]))
                self.assertEqual(["GET"], [method for method, _, _ in calls])
                self.assertTrue(connection.closed)
                self.assertEqual([], list(root.iterdir()))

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
        # A restarted controller has the original request, not the bundle.
        options, _, calls = inspection(args)
        self.assertEqual(MATCH, inspect_from_store(root, **options))
        self.assertEqual(["GET"], [method for method, _, _ in calls])
        self.assertEqual(before.st_ctime_ns, path.stat().st_ctime_ns)
        self.assertEqual(2, len(list(root.iterdir())))

    def test_store_inspection_after_expiry_is_one_exact_read_and_preserves_all_files(self):
        for stage in ("TEST", "PROD"):
            for kind in ("pages", "reader"):
                with self.subTest(stage=stage, kind=kind):
                    root, args = self.slot(), inputs(stage, kind)
                    materialize(root, *args, lambda: NOW)
                    request = read_request(args[0], stage)
                    options, connection, calls = inspection(args)

                    before = snapshot(root)
                    self.assertEqual(MATCH, inspect_from_store(root, **options))
                    self.assertEqual(before, snapshot(root))
                    self.assertEqual([("GET", key(stage, request["revision"], request["image"]))],
                                     [(method, path) for method, path, _ in calls])
                    self.assertTrue(connection.closed)
                    self.assertEqual([MAX_BUNDLE + 1], connection.response.reads)
                    self.refuse(materialize, root, *args, lambda: NOW)

    def test_store_inspection_requires_fresh_independent_selection_and_existing_private_slot(self):
        args = inputs()
        for problem in ("id", "release", "stage", "host", "foreign", "deadline", "clock", "late", "future",
                        "empty", "intent", "terminal", "partial", "scope", "mode", "extra", "locked"):
            with self.subTest(problem=problem):
                root = self.slot()
                options, _, calls = inspection(args)
                if problem != "empty":
                    materialize(root, *args, lambda: NOW)
                path = settings_path(root, args)
                intent, terminal = journal.names(read_request(args[0], args[2]))
                if problem == "id":
                    options["approved_id"] = "rstage-" + "a" * 64
                elif problem == "release":
                    options["release"] = options["release"].replace("c" * 64, "d" * 64)
                elif problem == "stage":
                    options["stage"] = "PROD"
                elif problem == "host":
                    options["store"].host = "other.invalid"
                elif problem == "foreign":
                    options["store"].stage = "PROD"
                elif problem == "deadline":
                    options["read_until"] = LATER
                elif problem == "clock":
                    options["read_until"] = LATER.replace(tzinfo=None)
                elif problem == "late":
                    options["clock"] = iter((LATER, options["read_until"])).__next__
                elif problem == "future":
                    options["clock"] = lambda: NOW - timedelta(seconds=1)
                elif problem == "intent":
                    (root / intent).write_bytes(b"{}")
                elif problem == "terminal":
                    (root / terminal).touch()
                elif problem == "partial":
                    path.write_bytes(path.read_bytes()[:32])
                elif problem == "scope":
                    path.write_bytes(path.read_bytes().replace(b'"Environment":"TEST"', b'"Environment":"PROD"'))
                elif problem == "mode":
                    path.chmod(0o640)
                elif problem == "extra":
                    (path.parent / "unexpected").touch()
                with journal.root_scope(root) as (_, fd):
                    if problem == "locked":
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.refuse(lambda: inspect_from_store(root, **options))
                self.assertEqual([], calls)

    def test_inspection_holds_on_ambiguous_read_mismatch_or_expired_read_authority(self):
        root, args = self.slot(), inputs("PROD", "reader")
        materialize(root, *args, lambda: NOW)
        path = settings_path(root, args)
        before = path.read_bytes()
        for problem, response in (
                ("disconnect", None), ("missing", SyntheticResponse(404, "BlobNotFound")),
                ("denied", SyntheticResponse(403)), ("partial", SyntheticResponse(206, raw=args[1])),
                ("different", SyntheticResponse(200, raw=inputs("PROD")[1])),
                ("deadline", None), ("reversed", None)):
            with self.subTest(problem=problem):
                options, connection, calls = inspection(args, response, fail=problem == "disconnect")
                if problem in ("deadline", "reversed"):
                    end = options["read_until"] if problem == "deadline" else NOW
                    options["clock"] = iter((LATER, LATER, end)).__next__
                self.refuse(lambda: inspect_from_store(root, **options))
                self.assertEqual(["GET"], [method for method, _, _ in calls])
                self.assertTrue(connection.closed)
                self.assertEqual(before, path.read_bytes())
                self.assertEqual(2, len(list(root.iterdir())))
                self.refuse(materialize, root, *args, lambda: NOW)

    def test_inspection_holds_on_settings_mismatch_or_replacement_during_read(self):
        for problem in ("different", "settings", "intent", "extra"):
            with self.subTest(problem=problem):
                root, args = self.slot(), inputs()
                materialize(root, *args, lambda: NOW)
                options, connection, calls = inspection(args)
                path = settings_path(root, args)
                if problem == "different":
                    value = json.loads(path.read_bytes())
                    value["Intelliman"]["Relay"]["Enabled"] = False
                    path.write_bytes(compact(value))
                before = path.read_bytes()

                def changed():
                    if problem in ("settings", "intent"):
                        target = path if problem == "settings" else root / journal.names(read_request(args[0], args[2]))[0]
                        copy = self.slot() / "copy"
                        copy.write_bytes(target.read_bytes())
                        copy.chmod(0o600)
                        copy.replace(target)
                    elif problem == "extra":
                        (path.parent / "unexpected").touch()
                    return connection.response

                with patch.object(connection, "getresponse", side_effect=changed):
                    self.refuse(lambda: inspect_from_store(root, **options))
                self.assertEqual(["GET"], [method for method, _, _ in calls])
                self.assertEqual(before, path.read_bytes())
                self.refuse(materialize, root, *args, lambda: NOW)

    def retained(self, stage="TEST", kind="pages"):
        root, args = self.slot(), inputs(stage, kind)
        request = read_request(args[0], stage)
        materialize(root, *args, lambda: NOW)
        proof = {key: request[key] for key in ("requestId", "revision", "image", "handoffDigest",
                                               "profileId", "profileDigest")}
        proof.update(observedUtc=utc_stamp(NOW), ownedPodCount=1, containerRoles=journal.expected_roles(request),
                     runningCount=0, unknownCount=0, additionalPodCount=0, settingsVerified=True,
                     identityVerified=True, localImageVerified=True, allOwnedPodsStopped=True,
                     providerContact=False, activated=False, freeBytes=journal.MIN_FREE_BYTES)
        terminal = journal.reconcile(root, request, stage, NOW, proof)
        return root, args, dict(approved_id=request["requestId"], release=request["image"],
                                terminal_bytes=compact(terminal))

    def test_retained_settings_match_is_historical_only_and_never_retries(self):
        expected = dict(retainedSettingsMatch=True, historicalProofMatch=True,
                        nativeStagingVerified=False, activation=False)
        for stage in ("TEST", "PROD"):
            for kind in ("pages", "reader"):
                with self.subTest(stage=stage, kind=kind):
                    root, args, pins = self.retained(stage, kind)
                    options, _, calls = inspection(args)
                    before = snapshot(root)
                    with (patch.object(journal, "reconcile", side_effect=AssertionError),
                          patch.object(journal, "create_private_once", side_effect=AssertionError)):
                        result = inspect_retained(root, *args[:3], LATER, **pins)
                        self.assertEqual(compact(expected), compact(result))
                        self.refuse(inspect, root, *args[:3], LATER)
                        self.refuse(lambda: inspect_from_store(root, **options))
                        self.refuse(materialize, root, *args, lambda: NOW)
                    self.assertEqual([], calls)
                    self.assertEqual(before, snapshot(root))

    def test_retained_proof_must_match_independent_selection_and_original_bytes(self):
        root, args, pins = self.retained()
        terminal = json.loads(pins["terminal_bytes"])
        other = dict(terminal, proof=dict(terminal["proof"], freeBytes=journal.MIN_FREE_BYTES + 1))
        # Even an otherwise valid second observation cannot substitute for the first.
        before = snapshot(root)
        for change in (dict(approved_id="rstage-" + "0" * 64), dict(release=pins["release"].replace("c" * 64, "d" * 64)),
                       dict(terminal_bytes=compact(other)), dict(terminal_bytes=pins["terminal_bytes"] + b" "),
                       dict(terminal_bytes=b"{}")):
            with self.subTest(field=next(iter(change))):
                self.refuse(lambda: inspect_retained(root, *args[:3], LATER, **{**pins, **change}))
        for payload, bundle, stage in (inputs(run="457")[:3], (args[0], inputs(kind="reader")[1], args[2]),
                                       (args[0], args[1], "PROD")):
            self.refuse(lambda: inspect_retained(root, payload, bundle, stage, LATER, **pins))
        with journal.root_scope(root) as (_, fd):
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.refuse(lambda: inspect_retained(root, *args[:3], LATER, **pins))
        self.assertEqual(before, snapshot(root))

    def test_matching_copies_cannot_qualify_an_invalid_historical_proof(self):
        root, args, pins = self.retained("PROD", "reader")
        request = read_request(args[0], args[2])
        path = root / journal.names(request)[1]
        original = json.loads(pins["terminal_bytes"])
        for change in (dict(observedUtc=utc_stamp(NOW - timedelta(seconds=1))),
                       dict(observedUtc=utc_stamp(LATER + timedelta(seconds=1))),
                       dict(requestId="rstage-" + "0" * 64), dict(containerRoles=["dapr", "server"]),
                       dict(settingsVerified=1), dict(runningCount=False), dict(activated=True)):
            with self.subTest(field=next(iter(change))):
                raw = compact(dict(original, proof=dict(original["proof"], **change)))
                path.write_bytes(raw)
                self.refuse(lambda: inspect_retained(root, *args[:3], LATER, **{**pins, "terminal_bytes": raw}))
                self.assertEqual(raw, path.read_bytes())

    def test_retained_inventory_is_never_repaired(self):
        for case in ("missing intent", "missing proof", "missing settings", "extra", "changed", "linked"):
            with self.subTest(case=case):
                root, args, pins = self.retained()
                intent, proof = (root / name for name in journal.names(read_request(args[0], args[2])))
                settings = settings_path(root, args)
                if case.startswith("missing"):
                    {"missing intent": intent, "missing proof": proof, "missing settings": settings}[case].unlink()
                elif case == "extra":
                    (root / "unknown").touch()
                elif case == "changed":
                    settings.write_bytes(settings.read_bytes().replace(b'"Enabled":true', b'"Enabled":false'))
                else:
                    os.link(proof, self.slot() / "link")
                before = snapshot(root)
                with patch.object(journal, "create_private_once", side_effect=AssertionError):
                    self.refuse(lambda: inspect_retained(root, *args[:3], LATER, **pins))
                self.assertEqual(before, snapshot(root))

    def test_retained_same_byte_replacement_during_comparison_stays_unconfirmed(self):
        root, args, pins = self.retained()
        intent, proof = (root / name for name in journal.names(read_request(args[0], args[2])))
        read = journal.read_private
        for target in (intent, proof, settings_path(root, args)):
            with self.subTest(target=target.name):
                copy = self.slot() / "copy"
                copy.write_bytes(target.read_bytes())
                copy.chmod(0o600)

                def replace(fd, name, *, limit):
                    data = read(fd, name, limit=limit)
                    if name == target.name and copy.exists():
                        copy.replace(target)
                    return data

                with patch.object(journal, "read_private", side_effect=replace):
                    self.refuse(lambda: inspect_retained(root, *args[:3], LATER, **pins))
                self.assertFalse(copy.exists())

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
