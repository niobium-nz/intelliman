from datetime import timedelta
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from edge_control import utc_stamp
from edge_handoff import compact
from native_routing_stage_request import make_request, read_request, expected_roles
from native_routing_stage_journal import intent, reconcile
from test_native_routing_stage_request import fixture, NOW


class JournalTests(unittest.TestCase):
    def setup(self,stage,kind="pages",run="456"):
        raw,ctx,receipt=fixture(stage,kind)
        req=read_request(make_request(receipt,ctx,raw,run,"b"*40,NOW),stage,NOW)
        proof={k:req[k] for k in ("requestId","revision","image","handoffDigest","profileId","profileDigest")}
        proof.update(observedUtc=utc_stamp(NOW),ownedPodCount=1,containerRoles=expected_roles(req),runningCount=0,
                     unknownCount=0,additionalPodCount=0,settingsVerified=True,identityVerified=True,localImageVerified=True,
                     allOwnedPodsStopped=True,providerContact=False,activated=False,freeBytes=12_500_000_000)
        return req,proof

    def test_intent_once_and_independently_verified_terminal_reopen(self):
        for stage in ("TEST","PROD"):
            for kind in ("pages","reader"):
                request,proof=self.setup(stage,kind)
                with TemporaryDirectory() as t:
                    t=str(Path(t).resolve())
                    self.assertTrue(intent(t,request,stage,NOW))
                    self.assertFalse(intent(t,request,stage,NOW+timedelta(seconds=1)))
                    later=NOW+timedelta(minutes=16)
                    proof["observedUtc"]=utc_stamp(later-timedelta(seconds=30))
                    final=reconcile(t,request,stage,later,proof)
                    self.assertTrue(final["nativeStagingVerified"]);self.assertFalse(final["activation"])
                    self.assertEqual(proof["observedUtc"],final["proof"]["observedUtc"])
                    self.assertEqual(final,reconcile(t,request,stage,later+timedelta(days=1)))
                    self.assertEqual(final,reconcile(t,request,stage,later+timedelta(days=1),dict(proof,observedUtc=utc_stamp(later))))
                    with self.assertRaises(ValueError):intent(t,request,stage,NOW)

    def test_unverified_or_uncertain_never_creates_success(self):
        request,proof=self.setup("TEST")
        with TemporaryDirectory() as t:
            t=str(Path(t).resolve())
            with self.assertRaises(FileNotFoundError):reconcile(t,request,"TEST",NOW,proof)
            self.assertTrue(intent(t,request,"TEST",NOW))
            for changes in ({"runningCount":1},{"unknownCount":1},{"additionalPodCount":1},{"settingsVerified":False},{"activated":True},
                           {"providerContact":True},{"containerRoles":["dapr","reader","server"]},{"containerRoles":["server","server"]},
                           {"freeBytes":12_499_999_999},{"requestId":"rstage-"+"1"*64},
                           {"observedUtc":utc_stamp(NOW-timedelta(seconds=1))},{"observedUtc":utc_stamp(NOW+timedelta(seconds=1))}):
                with self.subTest(changes=changes),self.assertRaises(ValueError):
                    reconcile(t,request,"TEST",NOW,dict(proof,**changes))
            with self.assertRaises(ValueError):reconcile(t,request,"TEST",NOW+timedelta(seconds=121),proof)
            self.assertFalse(intent(t,request,"TEST",NOW))
            self.assertEqual(1,len(list(Path(t).iterdir())))
        with TemporaryDirectory() as t:
            t=str(Path(t).resolve())
            with self.assertRaises(ValueError):intent(t,request,"TEST",NOW+timedelta(minutes=15))
            self.assertEqual([],list(Path(t).iterdir()))

    def test_same_profile_other_request_proof_and_old_observation_rejected(self):
        req,proof=self.setup("TEST")
        other,_=self.setup("TEST",run="457")
        with TemporaryDirectory() as t:
            t=str(Path(t).resolve())
            at=NOW+timedelta(seconds=10)
            self.assertTrue(intent(t,other,"TEST",at))
            with self.assertRaises(ValueError):
                reconcile(t,other,"TEST",at,dict(proof,observedUtc=utc_stamp(at)))
            with self.assertRaises(ValueError):
                reconcile(t,other,"TEST",at,dict(proof,requestId=other["requestId"]))
            self.assertEqual(1,len(list(Path(t).iterdir())))

    def test_noncanonical_root_and_nonregular_records_refuse(self):
        req,proof=self.setup("TEST")
        with TemporaryDirectory() as base:
            base=Path(base).resolve()
            root=base/"owner";root.mkdir(mode=0o700)
            link=base/"link";link.symlink_to(root,target_is_directory=True)
            for wrong in (link,link/".."/"owner"):
                with self.assertRaises(ValueError):intent(wrong,req,"TEST",NOW)
            path=root/(req["requestId"]+"-intent.json")
            os.mkfifo(path,0o600)
            with self.assertRaises(ValueError):intent(root,req,"TEST",NOW)
            with self.assertRaises(ValueError):reconcile(root,req,"TEST",NOW,proof)
            self.assertTrue(path.exists())
            path.unlink()
            path.write_text("{")
            path.chmod(0o600)
            with self.assertRaises(ValueError):intent(root,req,"TEST",NOW)
            self.assertEqual("{",path.read_text())
            path.unlink()
            self.assertTrue(intent(root,req,"TEST",NOW))
            verified=root/(req["requestId"]+"-verified.json")
            verified.symlink_to(path)
            with self.assertRaises(ValueError):reconcile(root,req,"TEST",NOW,proof)
            self.assertTrue(verified.is_symlink())

    def test_tampered_and_hardlinked_terminal_never_qualify(self):
        req,proof=self.setup("PROD")
        with TemporaryDirectory() as t:
            root=Path(t).resolve()
            self.assertTrue(intent(root,req,"PROD",NOW))
            final=reconcile(root,req,"PROD",NOW,proof)
            verified=root/(req["requestId"]+"-verified.json")
            duplicate=root/"duplicate";os.link(verified,duplicate)
            with self.assertRaises(ValueError):reconcile(root,req,"PROD",NOW)
            duplicate.unlink()
            self.assertEqual(final,reconcile(root,req,"PROD",NOW))
            corrupted={**final,"intentUtc":utc_stamp(NOW+timedelta(seconds=1))}
            verified.write_bytes(compact(corrupted))
            with self.assertRaises(ValueError):reconcile(root,req,"PROD",NOW)
            self.assertEqual(compact(corrupted),verified.read_bytes())



    def test_local_intent_rejects_type_equal_numeric_boolean(self):
        req,proof=self.setup("TEST")
        with TemporaryDirectory() as t:
            root=Path(t).resolve()
            self.assertTrue(intent(root,req,"TEST",NOW))
            path=root/(req["requestId"]+"-intent.json")
            broken=json.loads(path.read_bytes())
            self.assertEqual(1,broken["identity"]["sourceCount"])
            broken["identity"]["sourceCount"]=True
            path.write_bytes(compact(broken))
            with self.assertRaises(ValueError):intent(root,req,"TEST",NOW)
            with self.assertRaises(ValueError):reconcile(root,req,"TEST",NOW,proof)
            self.assertEqual(compact(broken),path.read_bytes())
