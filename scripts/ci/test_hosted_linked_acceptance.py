from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock

import hosted_linked_acceptance as linked
from onboarding_window import Lease, Snapshot
from onboarding_release_schema import COMMON, LEGACY

START = datetime(2026, 12, 26, 0, 0, tzinfo=timezone.utc)
IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "a" * 64
RECORD={"source": "b" * 40, "run": 123, "attempt": 1, "image": IMAGE,
        "image_id": "sha256:" + "c" * 64}
MODEL=SimpleNamespace(stage="TEST", name="intelliman-onboarding-test", server_image=IMAGE, schema=LEGACY,
                      scope="/subscriptions/11111111-1111-4111-8111-111111111111/resourceGroups/rg-intelliman-test/providers/")
LEASE=Lease("567/1",START+timedelta(minutes=30),"intelliman-onboarding-test--fixture","d"*40)
SNAPSHOT=Snapshot("Running",1,LEASE.revision,LEASE.tags,True)
RESULT={"schema":2,"mode":"full","environment":"TEST","managedLinkedAccounts":1,"historicalAccounts":1,
        "savedAliases":1,"firstEligibleGroups":3,"restoredEligibleGroups":3,"pauseElapsedMilliseconds":118000,
        "confirmedIndividualStopped":True,"sameSavedLinkRestored":True,"sameSavedLinkVerified":True,"noSend":True,"newQr":False,
        "catalogBindingsUnchanged":True,"pauseSubmissions":1}


def line(value):
    return linked.PREFIX + json.dumps(value).encode() + b"\r\n"


class LinkedAcceptanceTests(unittest.TestCase):
    def test_result_is_closed_aggregate_schema_only(self):
        self.assertEqual(RESULT,linked.receipt(b"untrusted console diagnostic\r\n"+line(RESULT)))
        self.assertIsNone(linked.receipt(line(RESULT).rstrip()))
        failure={"stage":"restored-group-http","httpStatus":503,"savedAliases":None,"eligibleGroups":None,"selectableSavedAliases":None,"providerCode":None}
        self.assertEqual({"unconfirmed":failure},linked.receipt(linked.FAILURE+json.dumps(failure).encode()+b"\n"))
        specific={**failure,"providerCode":"group-catalog-read"}
        self.assertEqual({"unconfirmed":specific},linked.receipt(linked.FAILURE+json.dumps(specific).encode()+b"\n"))
        specific={**failure,"providerCode":"group-provider-contract"}
        self.assertEqual({"unconfirmed":specific},linked.receipt(linked.FAILURE+json.dumps(specific).encode()+b"\n"))
        partial={**failure,"providerCode":"group-resume-submission","initialEligibleGroups":3,
                 "confirmedIndividualStopped":True,"pauseSubmissions":1}
        self.assertEqual({"unconfirmed":partial},linked.receipt(linked.FAILURE+json.dumps(partial).encode()+b"\n"))
        for invalid in ({**partial,"pauseSubmissions":2},{**partial,"initialEligibleGroups":0},
                        {**partial,"stage":"initial-group-http"},{**partial,"confirmedIndividualStopped":False}):
            with self.assertRaises(ValueError): linked.receipt(linked.FAILURE+json.dumps(invalid).encode()+b"\n")
        groups={**RESULT,"mode":"groups-only","confirmedIndividualStopped":False,"sameSavedLinkRestored":False,
                "restoredEligibleGroups":0,"pauseElapsedMilliseconds":0,"pauseSubmissions":0}
        self.assertEqual(groups,linked.receipt(line(groups)))
        for value in ({**RESULT,"accountAlias":"fictional"},{**RESULT,"newQr":True},{**RESULT,"pauseSubmissions":2},
                      {**RESULT,"firstEligibleGroups":0},{**RESULT,"confirmedIndividualStopped":False},
                      {**RESULT,"environment":"PROD"},{**RESULT,"schema":True},{**RESULT,"noSend":False},
                      {**RESULT,"pauseElapsedMilliseconds":240001}):
            with self.assertRaises(ValueError):
                linked.receipt(line(value))
        for raw in (line(RESULT)*2,linked.FAILURE+b"fictional detailed diagnostic\n",
                    linked.PREFIX+b'{"scope":"a","scope":"b"}\n',b'x'*(linked.LIMIT+1)):
            with self.assertRaises(ValueError):
                linked.receipt(raw)

    def test_run_once_on_exact_test_release_and_window(self):
        with tempfile.TemporaryDirectory() as folder:
            record=Path(folder)/"record.json"
            record.write_text(json.dumps(RECORD))
            execute=Mock(return_value=RESULT)
            report=Mock()
            linked.run(MODEL,LEASE,lambda: SNAPSHOT,report,record_path=record,now=lambda:START,execute=execute)
            execute.assert_called_once_with("11111111-1111-4111-8111-111111111111",900,False)
            report.assert_called_once_with({"status":"linked-acceptance-passed","image":IMAGE,
                                            "imageSource":RECORD["source"],"receipt":RESULT})
    
    def test_reject_wrong_release_scope_or_another_lease_and_short_deadline(self):
        with tempfile.TemporaryDirectory() as folder:
            record=Path(folder)/"record.json"
            record.write_text(json.dumps(RECORD))
            execute=Mock()
            for model,snapshot,now in [
                (SimpleNamespace(**{**vars(MODEL),"stage":"PROD"}),SNAPSHOT,START),
                (SimpleNamespace(**{**vars(MODEL),"server_image":"different"}),SNAPSHOT,START),
                (MODEL,Snapshot("Running",1,LEASE.revision,{},True),START),
                (MODEL,Snapshot("Running",0,LEASE.revision,LEASE.tags,True),START),
                (MODEL,Snapshot("Running",1,LEASE.revision,LEASE.tags,False),START),
                (MODEL,SNAPSHOT,START+timedelta(minutes=20)),
            ]:
                with self.subTest(stage=model.stage,snapshot=snapshot.power,now=now):
                    with self.assertRaises(ValueError):
                        linked.run(model,LEASE,lambda:snapshot,Mock(),record_path=record,
                                   now=lambda:now,execute=execute)
            execute.assert_not_called()

    def test_groups_only_can_never_claim_full_acceptance(self):
        with tempfile.TemporaryDirectory() as folder:
            record=Path(folder)/"record.json";record.write_text(json.dumps(RECORD))
            groups={**RESULT,"mode":"groups-only","confirmedIndividualStopped":False,"sameSavedLinkRestored":False,
                    "restoredEligibleGroups":0,"pauseElapsedMilliseconds":0,"pauseSubmissions":0}
            execute=Mock(return_value=groups);report=Mock()
            linked.run(MODEL,LEASE,lambda:SNAPSHOT,report,record_path=record,now=lambda:START,
                       execute=execute,groups_only=True)
            execute.assert_called_once_with("11111111-1111-4111-8111-111111111111",300,True)
            self.assertEqual("linked-groups-diagnosis-passed",report.call_args.args[0]["status"])
            report=Mock()
            with self.assertRaises(ValueError):
                linked.run(MODEL,LEASE,lambda:SNAPSHOT,report,record_path=record,now=lambda:START,
                           execute=Mock(return_value=groups))
            report.assert_not_called()

    def test_uncertain_command_never_repeats_and_never_reports_pass(self):
        with tempfile.TemporaryDirectory() as folder:
            record=Path(folder)/"record.json"
            record.write_text(json.dumps(RECORD))
            for value in (None,{"unconfirmed":{"stage":"pause-not-confirmed","httpStatus":None,"savedAliases":None,"eligibleGroups":None,"selectableSavedAliases":None,"providerCode":None}}):
                execute=Mock(return_value=value)
                report=Mock()
                with self.assertRaises(ValueError):
                    linked.run(MODEL,LEASE,lambda: SNAPSHOT,report,record_path=record,now=lambda:START,execute=execute)
                execute.assert_called_once()
                self.assertEqual("linked-acceptance-unconfirmed",report.call_args.args[0]["status"])
                self.assertTrue(report.call_args.args[0]["noAutomaticRetry"])
            # A lost or transferred lease after return cannot claim a pass.
            execute=Mock(return_value=RESULT)
            inspect=Mock(side_effect=[SNAPSHOT,Snapshot("Stopped",0,LEASE.revision,{},True)])
            report=Mock()
            with self.assertRaises(ValueError):
                linked.run(MODEL,LEASE,inspect,report,record_path=record,now=lambda:START,execute=execute)
            execute.assert_called_once()
            report.assert_not_called()


    def test_common_release_uses_verified_configured_host_legacy_command_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            record=Path(folder)/"record.json";record.write_text(json.dumps(RECORD))
            common=SimpleNamespace(**{**vars(MODEL),"schema":COMMON,"stable_host":"qa.fixture.invalid"})
            execute=Mock(return_value=RESULT); report=Mock()
            linked.run(common,LEASE,lambda:SNAPSHOT,report,record_path=record,now=lambda:START,execute=execute)
            execute.assert_called_once_with(MODEL.scope.split("/")[2],900,False,expected_host="qa.fixture.invalid")
            self.assertEqual(linked.COMMAND,linked.acceptance_command(False))
            self.assertEqual(linked.GROUPS_COMMAND+" qa.fixture.invalid",linked.acceptance_command(True,"qa.fixture.invalid"))
            for host in ("https://fixture.invalid","fixture.invalid;echo", "127.0.0.1"):
                with self.assertRaises(ValueError):linked.acceptance_command(False,host)


if __name__=="__main__":
    unittest.main()
