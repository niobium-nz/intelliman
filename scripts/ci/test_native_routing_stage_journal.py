from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from native_routing_stage_request import make_request, read_request
from native_routing_stage_journal import intent, reconcile
from test_native_routing_stage_request import fixture, NOW


class JournalTests(unittest.TestCase):
    def setup(self,stage):
        raw,ctx,receipt=fixture(stage)
        req=read_request(make_request(receipt,ctx,raw,"456","b"*40,NOW),stage,NOW)
        proof={k:req[k] for k in ("revision","image","handoffDigest","profileId","profileDigest")}
        proof.update(ownedPodCount=1,selectedContainerCount=2,runningCount=0,unknownCount=0,additionalPodCount=0,settingsVerified=True,
                     identityVerified=True,localImageVerified=True,allOwnedPodsStopped=True,providerContact=False,
                     activated=False,freeBytes=12_500_000_000)
        return req,proof

    def test_intent_once_and_independently_verified_terminal_reopen(self):
        for stage in ("TEST","PROD"):
            request,proof=self.setup(stage)
            with TemporaryDirectory() as t:
                self.assertTrue(intent(t,request,stage,NOW))
                self.assertFalse(intent(t,request,stage,NOW+timedelta(seconds=1)))
                final=reconcile(t,request,stage,NOW+timedelta(minutes=16),proof,2)
                self.assertTrue(final["nativeStagingVerified"]);self.assertFalse(final["activation"])
                self.assertEqual(final,reconcile(t,request,stage,NOW+timedelta(minutes=17),proof,2))
                with self.assertRaises(ValueError):intent(t,request,stage,NOW)

    def test_unverified_or_uncertain_never_creates_success(self):
        request,proof=self.setup("TEST")
        with TemporaryDirectory() as t:
            with self.assertRaises(FileNotFoundError):reconcile(t,request,"TEST",NOW,proof,2)
            self.assertTrue(intent(t,request,"TEST",NOW))
            for change in ({"runningCount":1},{"unknownCount":1},{"additionalPodCount":1},{"settingsVerified":False},{"activated":True},
                           {"providerContact":True},{"selectedContainerCount":3},{"freeBytes":12_499_999_999}):
                with self.subTest(change=change),self.assertRaises(ValueError):
                    reconcile(t,request,"TEST",NOW,dict(proof,**change),2)
            self.assertFalse(intent(t,request,"TEST",NOW))
            self.assertEqual(1,len(list(Path(t).iterdir())))
        with TemporaryDirectory() as t:
            with self.assertRaises(ValueError):intent(t,request,"TEST",NOW+timedelta(minutes=15))
            self.assertEqual([],list(Path(t).iterdir()))
