"""Pure timing, cancellation and lease tests. Never starts an actual process."""
from datetime import datetime, timedelta, timezone
import unittest

from onboarding_window import Lease, OperationInProgress, Snapshot, Window, WINDOW, DEADLINE, REVISION, PHASE

SOURCE = "a" * 40
REV = "intelliman-onboarding-test--fixture"
START = datetime(2026, 12, 25, 0, 0, tzinfo=timezone.utc)


class Fixture:
    def __init__(self):
        self.clock = START
        self.power = "Stopped"
        self.replicas = 0
        self.revision = REV
        self.tags = {"other-owner": "preserved"}
        self.native = True
        self.available = True
        self.patch_calls = []
        self.starts = 0
        self.stops = 0
        self.reports = []
        self.start_fault = None
        self.stop_fault = None
        self.claim_fault = None
        self.after_sleep = None
        self.allow_recovery = False

    def inspect(self):
        return Snapshot(self.power, self.replicas, self.revision, dict(self.tags), self.native)

    def patch(self, operation, tags):
        self.patch_calls.append((operation, dict(tags)))
        if operation == "Merge":
            self.tags.update(tags)
            if self.claim_fault:
                raise self.claim_fault
        elif operation == "Delete":
            for key, value in tags.items():
                if self.tags.get(key) == value:
                    del self.tags[key]
        else:
            raise AssertionError("Unexpected mutation")

    def start(self):
        self.starts += 1
        self.power, self.replicas = "Running", 1
        if self.start_fault:
            raise self.start_fault

    def stop(self):
        self.stops += 1
        if self.stop_fault == "not-stopped":
            raise TimeoutError("uncertain")
        self.power, self.replicas = "Stopped", 0
        if self.stop_fault:
            raise self.stop_fault

    def now(self):
        return self.clock

    def sleep(self, seconds):
        self.clock += timedelta(seconds=seconds)
        if self.after_sleep:
            self.after_sleep()

    def controller(self):
        return Window(inspect=self.inspect, patch=self.patch, start=self.start, stop=self.stop,
                      now=self.now, sleep=self.sleep, report=self.reports.append, verify_available=lambda: self.available,
                      authorize_recovery=lambda lease: self.allow_recovery)


class WindowTests(unittest.TestCase):
    def test_rejected_claim_guard_never_starts_and_retires_only_own_stopped_lease(self):
        for fails_after_claim in (False,True):
            f=Fixture()
            def guard(snapshot):
                return fails_after_claim and WINDOW not in snapshot.tags
            with self.assertRaises(ValueError):
                f.controller().open(owner="123/1",source=SOURCE,minutes=10,claim_guard=guard)
            self.assertEqual((0,0),(f.starts,f.stops))
            self.assertEqual({"other-owner":"preserved"}, f.tags)
            self.assertEqual(["Merge","Delete"] if fails_after_claim else [],[x[0] for x in f.patch_calls])

    def test_bounded_window_single_start_stop_and_only_owned_tags_retired(self):
        for minutes in (10, 20, 30):
            f = Fixture()
            f.controller().open(owner="123/1", source=SOURCE, minutes=minutes)
            self.assertEqual(1, f.starts)
            self.assertEqual(1, f.stops)
            self.assertEqual(START + timedelta(minutes=minutes, seconds=2), f.clock)
            self.assertEqual({"other-owner": "preserved"}, f.tags)
            self.assertEqual(["available", "stopped"], [item["status"] for item in f.reports])
            self.assertEqual(0, f.replicas)
            self.assertEqual(["Merge", "Merge", "Merge", "Delete"], [item[0] for item in f.patch_calls])
            marker = f.patch_calls[1][1][PHASE]
            self.assertRegex(marker, r"^available/123/1/[a-f0-9]{64}$")
            self.assertEqual({PHASE: marker.replace("available/", "closing/")}, f.patch_calls[2][1])
            self.assertEqual({**f.patch_calls[0][1], **f.patch_calls[2][1]}, f.patch_calls[3][1])

    def test_no_start_if_missing_native_auth_not_stopped_or_foreign_window(self):
        for change in (lambda f: setattr(f, "native", False), lambda f: setattr(f, "power", "Running"),
                       lambda f: f.tags.update(Lease("222/1", START + timedelta(minutes=20), REV, SOURCE).tags),
                       lambda f: f.tags.update({WINDOW.upper(): "123/1"})):
            f = Fixture()
            change(f)
            before = dict(f.tags)
            with self.assertRaises(ValueError):
                f.controller().open(owner="123/1", source=SOURCE, minutes=30)
            self.assertEqual(0, f.starts)
            self.assertEqual(0, f.stops)
            self.assertEqual(before, f.tags)
            self.assertEqual([], f.patch_calls)

    def test_start_power_and_native_policy_may_settle_before_readiness(self):
        f = Fixture()
        def start():
            f.starts += 1
            f.power, f.native = "Progressing", False
        def settle():
            # Azure can report running before native policy/readiness has settled.
            seconds = (f.clock - START).total_seconds()
            if seconds >= 12 and f.power != "Stopped":
                f.power, f.native, f.replicas = "Running", True, 1
            elif seconds >= 4 and f.power != "Stopped":
                f.power, f.native = "Running", False
        f.start = start
        f.after_sleep = settle
        f.controller().open(owner="123/1", source=SOURCE, minutes=10)
        self.assertEqual((1, 1), (f.starts, f.stops))
        self.assertEqual(["available", "stopped"], [row["status"] for row in f.reports])
        self.assertEqual({"other-owner": "preserved"}, f.tags)

    def test_only_explicit_power_conflict_can_retry_stop_after_observing_same_lease(self):
        f = Fixture()
        f.available = False
        original = f.stop
        def delayed_stop():
            if f.stops == 0:
                f.stops += 1
                raise OperationInProgress("Start has not yet settled.")
            original()
        f.stop = delayed_stop
        with self.assertRaises(ValueError):
            f.controller().open(owner="123/1", source=SOURCE, minutes=10)
        self.assertEqual((1, 2), (f.starts, f.stops))
        self.assertEqual("Stopped", f.power)
        self.assertEqual({"other-owner": "preserved"}, f.tags)

    def test_explicit_stop_conflict_never_retries_after_ownership_changed(self):
        f = Fixture()
        f.available = False
        def reject():
            f.stops += 1
            raise OperationInProgress("Start has not settled.")
        f.stop = reject
        f.after_sleep = lambda: setattr(f, "revision", "intelliman-onboarding-test--different")
        with self.assertRaises(ValueError):
            f.controller().open(owner="123/1", source=SOURCE, minutes=10)
        self.assertEqual((1, 1), (f.starts, f.stops))
        self.assertIn(WINDOW, f.tags)

    def test_uncertain_start_is_not_retried_and_owned_revision_is_closed(self):
        f = Fixture()
        f.start_fault = TimeoutError("start accepted but reply lost")
        with self.assertRaises(TimeoutError):
            f.controller().open(owner="123/1", source=SOURCE, minutes=10)
        self.assertEqual((1, 1), (f.starts, f.stops))
        self.assertEqual("Stopped", f.power)
        self.assertEqual({"other-owner": "preserved"}, f.tags)

    def test_uncertain_start_while_still_stopped_requires_one_explicit_cancel_and_retains_lease_if_uncertain(self):
        for refused in (False, True):
            f = Fixture()
            def delayed():
                f.starts += 1
                raise TimeoutError("Start may be delayed.")
            f.start = delayed
            if refused:
                f.stop_fault = "not-stopped"
            with self.assertRaises(ValueError if refused else TimeoutError):
                f.controller().open(owner="123/1", source=SOURCE, minutes=10)
            self.assertEqual((1, 1), (f.starts, f.stops))
            self.assertEqual(refused, WINDOW in f.tags)

    def test_lost_claim_response_never_starts_and_exact_committed_tag_retires(self):
        f = Fixture()
        f.claim_fault = TimeoutError("claim reply lost")
        with self.assertRaises(TimeoutError):
            f.controller().open(owner="123/1", source=SOURCE, minutes=10)
        self.assertEqual((0, 0), (f.starts, f.stops))
        self.assertEqual({"other-owner": "preserved"}, f.tags)
        self.assertEqual(["Merge", "Delete"], [item[0] for item in f.patch_calls])

    def test_native_probe_failure_and_drift_close_owned_window_without_repeat(self):
        for configure in (lambda f: setattr(f, "available", False),
                          lambda f: setattr(f, "after_sleep", lambda: setattr(f, "native", False))):
            f = Fixture()
            configure(f)
            with self.assertRaises(ValueError):
                f.controller().open(owner="123/1", source=SOURCE, minutes=10)
            self.assertEqual((1, 1), (f.starts, f.stops))
            self.assertEqual("Stopped", f.power)
            self.assertEqual({"other-owner": "preserved"}, f.tags)

    def test_unrelated_revision_during_window_is_never_stopped(self):
        f = Fixture()
        f.after_sleep = lambda: setattr(f, "revision", "intelliman-onboarding-test--other")
        with self.assertRaises(ValueError):
            f.controller().open(owner="123/1", source=SOURCE, minutes=10)
        self.assertEqual((1, 0), (f.starts, f.stops))
        self.assertTrue(WINDOW in f.tags)
        self.assertEqual(REV, f.tags[REVISION])

    def test_uncertain_stop_retains_lease_and_expired_verified_recovery_closes_exact_once(self):
        f = Fixture()
        f.stop_fault = "not-stopped"
        with self.assertRaises(ValueError):
            f.controller().open(owner="123/1", source=SOURCE, minutes=10)
        self.assertEqual((1, 1), (f.starts, f.stops))
        self.assertEqual("123/1", f.tags[WINDOW])
        with self.assertRaises(ValueError):
            f.controller().reconcile_expired()
        self.assertEqual(1, f.stops)
        f.allow_recovery = True
        f.stop_fault = None
        f.controller().reconcile_expired()
        self.assertEqual(2, f.stops)
        self.assertEqual({"other-owner": "preserved"}, f.tags)
        self.assertEqual(0, f.replicas)
        f.controller().reconcile_expired()
        self.assertEqual(2, f.stops)

    def test_lost_stop_reply_is_reconciled_by_power_readback_not_repeat(self):
        f = Fixture()
        f.stop_fault = TimeoutError("stop accepted but response lost")
        f.controller().open(owner="123/1", source=SOURCE, minutes=10)
        self.assertEqual((1, 1), (f.starts, f.stops))
        self.assertEqual({"other-owner": "preserved"}, f.tags)

    def test_recovery_does_not_close_an_unexpired_or_changed_window(self):
        f = Fixture()
        f.allow_recovery = True
        f.tags.update(Lease("222/1", START + timedelta(minutes=1), REV, SOURCE).tags)
        f.power, f.replicas = "Running", 1
        with self.assertRaises(ValueError):
            f.controller().reconcile_expired()
        f.clock += timedelta(minutes=1)
        f.revision = "intelliman-onboarding-test--different"
        with self.assertRaises(ValueError):
            f.controller().reconcile_expired()
        self.assertEqual(0, f.stops)


if __name__ == "__main__":
    unittest.main()
