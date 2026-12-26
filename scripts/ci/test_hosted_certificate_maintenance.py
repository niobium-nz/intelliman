"""Fictional expiry/lease/renewal tests, no TLS or Azure calls."""
from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch
import unittest

from hosted_certificate_status import observe
from hosted_certificate_renewal import Renewal
from hosted_operator_policy import PERMANENT_HOSTS
from onboarding_window import Lease, Snapshot, WINDOW
from test_hosted_operator_policy import expect, meta
from test_onboarding_window import Fixture, START, SOURCE, REV


class CertificateTests(unittest.TestCase):
    def test_public_tls_read_only_threshold_and_unknown(self):
        self.assertEqual("valid", observe("TEST", "qa.fixture.invalid", reader=lambda _:START+timedelta(days=46), now=lambda:START)["status"])
        self.assertEqual("renewal-due", observe("PROD", "prod.fixture.invalid", reader=lambda _:START+timedelta(days=45), now=lambda:START)["status"])
        def failed(_):raise OSError("private marker")
        result=observe("TEST","qa.fixture.invalid",reader=failed,now=lambda:START)
        self.assertEqual("certificate-unconfirmed",result["status"])
        self.assertIsNone(result["expiresUtc"])
        self.assertFalse(result["runtimeStarted"])
        self.assertNotIn("private marker",repr(result))

    def test_unconfigured_or_noncanonical_host_is_not_contacted(self):
        for host in (None, "", "https://fixture.invalid", "127.0.0.1"):
            observed=observe("TEST",host,reader=lambda _:self.fail("unexpected TLS"),now=lambda:START)
            self.assertEqual("certificate-unconfirmed",observed["status"])
        called=[]
        observe("PROD","configured.example.invalid",reader=lambda h:called.append(h) or START+timedelta(days=60),now=lambda:START)
        self.assertEqual(["configured.example.invalid"],called)

    def test_renewal_not_due_never_starts_or_writes(self):
        f=Fixture()
        renewal, writes, _=self.fixture(f, START+timedelta(days=60))
        self.assertIsNone(renewal.plan())
        self.assertEqual((0,0,[]),(f.starts,f.stops,writes))
        self.assertEqual("certificate-not-due",f.reports[-1]["status"])

    def fixture(self, f, old, *, outcome="renewed"):
        model=expect(); app,_,_=meta(model); alias=PERMANENT_HOSTS['TEST']; cert_id=model.environment_id+'/managedCertificates/fixture'
        app['properties']['configuration']['ingress']['customDomains']=[{"name":alias,"bindingType":"SniEnabled","certificateId":cert_id}]
        cert={"id":cert_id,"properties":{"subjectName":alias,"domainControlValidation":"CNAME","provisioningState":"Succeeded"},"tags":{"keep":"this"}}
        writes=[]
        def read(path,_):
            if path==model.app_id:return deepcopy(app)
            if path==cert_id:return deepcopy(cert)
            raise AssertionError("unexpected read")
        def put(path,version,body):
            self.assertEqual(cert_id,path);self.assertEqual("CNAME",body["properties"]["domainControlValidation"]);self.assertEqual({"keep":"this"},body["tags"])
            writes.append(path)
            if outcome=="uncertain":raise RuntimeError("lost reply")
            if outcome=="changed":f.revision="intelliman-onboarding-test--other"
            return 202
        def tls(host):
            self.assertEqual(alias,host)
            return START+timedelta(days=180) if writes and outcome=="renewed" else old
        renewal=Renewal(model,inspect=f.inspect,read=read,put=put,report=f.reports.append,tls=tls,now=f.now,sleep=f.sleep)
        return renewal,writes,app

    def test_verified_expiry_change_closes_same_window(self):
        f=Fixture(); old=START+timedelta(days=20); renewal,writes,_=self.fixture(f,old)
        self.assertEqual(old,renewal.plan())
        f.controller().open(owner="123/1",source=SOURCE,minutes=10,maintenance=lambda lease:renewal.renew(lease,old))
        self.assertEqual((1,1,1),(f.starts,f.stops,len(writes)))
        self.assertEqual(["maintenance-ready","certificate-renewed","stopped"],[x["status"] for x in f.reports])
        self.assertNotIn(WINDOW,f.tags)

    def test_unconfirmed_expiry_or_lost_update_never_retries_closes_owned(self):
        for outcome in ("pending","uncertain"):
            f=Fixture(); old=START+timedelta(days=20); renewal,writes,_=self.fixture(f,old,outcome=outcome)
            with self.assertRaises((ValueError,RuntimeError)):
                f.controller().open(owner="123/1",source=SOURCE,minutes=10,maintenance=lambda lease:renewal.renew(lease,old))
            self.assertEqual((1,1,1),(f.starts,f.stops,len(writes)))
            self.assertNotIn(WINDOW,f.tags)

    def test_wrong_stage_certificate_never_writes_and_changed_revision_not_stopped(self):
        f=Fixture(); old=START+timedelta(days=20); renewal,writes,app=self.fixture(f,old)
        app['properties']['configuration']['ingress']['customDomains'][0]['certificateId']='/foreign'
        with self.assertRaises(ValueError):renewal.plan()
        self.assertEqual([],writes)
        f=Fixture(); renewal,writes,_=self.fixture(f,old,outcome="changed")
        with self.assertRaises(ValueError):
            f.controller().open(owner="123/1",source=SOURCE,minutes=10,maintenance=lambda lease:renewal.renew(lease,old))
        self.assertEqual((1,0,1),(f.starts,f.stops,len(writes)))
        self.assertIn(WINDOW,f.tags)

if __name__=="__main__":
    unittest.main()
