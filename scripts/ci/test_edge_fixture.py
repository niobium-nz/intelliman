import unittest
from copy import deepcopy

from edge_fixture import fixture_body, fixture_path, run_fixture, reconcile_fixture, validate

SOURCE="a"*40
RUN="12345"


class Store:
    def __init__(self, lost=False, foreign=False, lost_delete=False):
        self.data=None
        self.puts=0
        self.deletes=[]
        self.lost=lost
        self.foreign=foreign
        self.lost_delete=lost_delete

    def read_fixture(self, run):
        self.path=fixture_path(run,"1")
        return self.data

    def create_fixture(self,run,data):
        self.puts+=1
        self.data=(b"foreign" if self.foreign else data,'"fixture-etag"')
        if self.lost:raise OSError("simulated lost create reply")

    def delete_fixture(self,run,etag):
        self.deletes.append((run,etag))
        if etag!=self.data[1]:raise ValueError("wrong etag")
        self.data=None
        if self.lost_delete:raise OSError("simulated lost delete reply")


class NativeFixtureTests(unittest.TestCase):
    def test_unique_fixture_prefix_and_actual_shape(self):
        self.assertEqual("/routing-edge-handoffs/test-fixtures/12345-1.json",fixture_path(RUN,"1"))
        body=fixture_body(RUN,SOURCE)
        self.assertNotIn(b"100@g.us",body)
        self.assertEqual(2,validate(body,RUN,SOURCE)["profiles"])
        for run,attempt in (("../data","1"),("123","2")):
            with self.assertRaises(ValueError):
                fixture_path(run,attempt)
        with self.assertRaises(ValueError):
            validate(body,"999",SOURCE)

    def test_conditional_cleanup_and_no_repeated_action_on_lost_reply(self):
        for lost,lost_delete in ((False,False),(True,False),(False,True)):
            store=Store(lost=lost,lost_delete=lost_delete)
            out=run_fixture(store,RUN,SOURCE)
            self.assertTrue(out["finalAbsent"])
            self.assertFalse(out["providerCall"])
            self.assertFalse(out["runtimeStarted"])
            self.assertEqual(1,store.puts)
            self.assertEqual([(RUN,'"fixture-etag"')],store.deletes)
            self.assertIsNone(store.data)

    def test_planned_interruption_uses_actual_cleanup_and_refuses_uncertain_absence(self):
        store=Store(lost_delete=True)
        out=run_fixture(store,RUN,SOURCE,interrupt_after_readback=True)
        self.assertTrue(out["plannedInterruptionAfterReadback"])
        self.assertTrue(out["finalAbsent"])
        self.assertEqual(1,store.puts)
        self.assertEqual([(RUN,'"fixture-etag"')],store.deletes)
        self.assertIsNone(store.data)
        class RefusedDelete(Store):
            def delete_fixture(self,run,etag):
                self.deletes.append((run,etag)) # deletion did not occur
        retained=RefusedDelete()
        with self.assertRaises(ValueError):
            run_fixture(retained,RUN,SOURCE,interrupt_after_readback=True)
        self.assertEqual(1,len(retained.deletes))
        self.assertEqual(fixture_body(RUN,SOURCE),retained.data[0])

    def test_real_interruption_after_conditional_create_is_not_reported_success(self):
        class Interrupted(Store):
            def create_fixture(self,run,data):
                super().create_fixture(run,data)
                raise InterruptedError("actual cancellation")
        store=Interrupted()
        # InterruptedError inherits OSError; the current response-lost handler
        # must preserve cancellation rather than claim a successful normal run.
        with self.assertRaises(InterruptedError):
            run_fixture(store,RUN,SOURCE)
        self.assertEqual(1,store.puts)
        self.assertEqual([(RUN,'"fixture-etag"')],store.deletes)
        self.assertIsNone(store.data)

    def test_reconcile_exact_retained_fixture_and_refuse_foreign(self):
        store=Store()
        store.data=(fixture_body(RUN,SOURCE),'"old"')
        result=reconcile_fixture(store,RUN,SOURCE,apply=False)
        self.assertTrue(result["retainedFixtureVerified"])
        self.assertFalse(result["finalAbsent"])
        self.assertEqual([],store.deletes)
        result=reconcile_fixture(store,RUN,SOURCE,apply=True)
        self.assertTrue(result["finalAbsent"])
        self.assertEqual([(RUN,'"old"')],store.deletes)
        store.data=(b"foreign",'"other"')
        with self.assertRaises(ValueError):
            reconcile_fixture(store,RUN,SOURCE,apply=True)
        self.assertEqual(b"foreign",store.data[0])

    def test_preexisting_or_foreign_response_preserved(self):
        existing=Store();existing.data=(b"foreign",'"existing"')
        with self.assertRaises(ValueError):
            run_fixture(existing,RUN,SOURCE)
        self.assertEqual(0,existing.puts)
        self.assertEqual([],existing.deletes)
        foreign=Store(foreign=True)
        with self.assertRaises(ValueError):
            run_fixture(foreign,RUN,SOURCE)
        self.assertEqual(1,foreign.puts)
        self.assertEqual([],foreign.deletes)
        self.assertEqual(b"foreign",foreign.data[0])


if __name__=="__main__":
    unittest.main()
