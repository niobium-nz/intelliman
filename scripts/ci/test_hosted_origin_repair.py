"""Fictional sealed run proofs and one-time repair admission tests only."""
from dataclasses import dataclass
import unittest
from unittest.mock import Mock

from hosted_origin_repair import (REPO, WORKFLOW, PAGE_SIZE, repair_title, repair_attempt_once,
    current_protected_main, derive_commitment_key, observation_commitment, verify_commitment)

SOURCE = "a"*40
RUN = 5678
PREVIEW = 1234
CLIENT = "11111111-2222-3333-4444-555555555555"
NATIVE = {"workflow_id": 19, "path": WORKFLOW, "event":"workflow_dispatch", "head_branch":"main","run_attempt":1}

def fixture(stage="TEST", prior=None, length=1):
    expected = {**NATIVE, "id": RUN, "head_sha": SOURCE, "status":"in_progress",
                "display_title":repair_title(stage, PREVIEW)}
    repo = {"full_name": REPO, "id": 41}
    current = {**expected, "repository": repo, "head_repository":repo, "event":"workflow_dispatch",
               "head_branch":"main", "path":WORKFLOW}
    rows = [expected] + [{**NATIVE, "id":8000+i, "display_title":f"Hosted operator installation ({stage.lower()} / preview)"}
                         for i in range(length-1)]
    if prior is not None:
        rows.append({**NATIVE,**prior})
    responses = {f"actions/runs/{RUN}/attempts/1": current,
                 "branches/main":{"name":"main","protected":True,"commit":{"sha":SOURCE}}}
    for start in range(0,len(rows),PAGE_SIZE):
        responses["actions/workflows/install-hosted-operator.yml/runs"
                  f"?branch=main&event=workflow_dispatch&per_page={PAGE_SIZE}&page={start//PAGE_SIZE+1}"] = {
            "total_count":len(rows),"workflow_runs":rows[start:start+PAGE_SIZE]}
    return responses

class OriginRepairCustodyTests(unittest.TestCase):
    def test_single_native_attempt_exact_current_and_other_environment_not_confused(self):
        for stage in ("TEST","PROD"):
            other = "PROD" if stage == "TEST" else "TEST"
            responses = fixture(stage,{"id":7890,"display_title":repair_title(other,PREVIEW),
                                      "status":"failure"}, length=PAGE_SIZE+1)
            reader=Mock(side_effect=responses.__getitem__)
            repair_attempt_once(RUN,stage,SOURCE,PREVIEW,reader)
            current_protected_main(SOURCE,reader)
            self.assertEqual(4,reader.call_count)

    def test_every_distinct_prior_or_concurrent_same_environment_repair_refuses_even_while_absent(self):
        for stage in ("TEST","PROD"):
            for status in ("completed","queued","in_progress","waiting","cancelled"):
                for title in (repair_title(stage,PREVIEW), repair_title(stage,PREVIEW-1),
                              f"Hosted operator installation ({stage.lower()} / repair-origin)"):
                    responses=fixture(stage,{"id":7890,"display_title":title,"status":status,
                                             "conclusion":"failure"})
                    with self.assertRaises(ValueError):
                        repair_attempt_once(RUN,stage,SOURCE,PREVIEW,responses.__getitem__)

    def test_fail_closed_missing_current_stale_branch_retries_and_incomplete_history(self):
        base=f"actions/runs/{RUN}/attempts/1"
        page="actions/workflows/install-hosted-operator.yml/runs?branch=main&event=workflow_dispatch&per_page=20&page=1"
        for mutate in (
                lambda v:v[base].update(run_attempt=2),
                lambda v:v[base].update(head_sha="b"*40),
                lambda v:v[base].update(display_title=repair_title("TEST",PREVIEW+1)),
                lambda v:v[base].update(status="completed"),
                lambda v:v[page]["workflow_runs"][0].update(id=8888),
                lambda v:v[page].update(total_count=2),
                lambda v:v[page]["workflow_runs"][0].update(run_attempt=2),
                lambda v:v[page].update(total_count=1001),
                lambda v:v[page].update(total_count=1000),
                lambda v:v[page]["workflow_runs"][0].update(workflow_id=99),
                lambda v:v[page]["workflow_runs"][0].update(path="other-workflow.yml"),
                lambda v:v[page]["workflow_runs"][0].update(display_title="unknown-history-title"),
                lambda v:v[base].update(head_repository={"full_name":"other/repo","id":42}),
        ):
            responses=fixture("TEST");mutate(responses)
            with self.assertRaises(ValueError):
                repair_attempt_once(RUN,"TEST",SOURCE,PREVIEW,responses.__getitem__)
        responses=fixture("TEST",length=PAGE_SIZE)
        responses[page]["total_count"]=1000
        reader=Mock(side_effect=responses.__getitem__)
        with self.assertRaises(ValueError):
            repair_attempt_once(RUN,"TEST",SOURCE,PREVIEW,reader)
        self.assertEqual(2,reader.call_count) # reject before attempting page 2
        other=fixture("TEST",{"id":9999,"display_title":"unrecognized native operation"})
        with self.assertRaises(ValueError):
            repair_attempt_once(RUN,"TEST",SOURCE,PREVIEW,other.__getitem__)
        for row in ({"name":"main","protected":False,"commit":{"sha":SOURCE}},
                    {"name":"main","protected":True,"commit":{"sha":"b"*40}},
                    {"name":"branch","protected":True,"commit":{"sha":SOURCE}}, {}):
            with self.assertRaises(ValueError):
                current_protected_main(SOURCE,lambda _:row)

    def test_domain_separated_commitment_binds_private_scope_run_source_and_exact_observation(self):
        @dataclass
        class Fixture:
            label: str
        guard="e"*64
        key=derive_commitment_key(guard)
        self.assertNotEqual(bytes.fromhex(guard),key)
        actual=observation_commitment(key,SOURCE,PREVIEW,CLIENT,Fixture("target"),Fixture("old"),
                                     Fixture("fictional-private-observation"),Fixture("plan"))
        self.assertRegex(actual,r"^[a-f0-9]{64}$")
        self.assertNotIn("fictional",actual)
        verify_commitment(actual,actual)
        for k,source,run,target,old,observation,plan in (
            (derive_commitment_key("d"*64),SOURCE,PREVIEW,"target","old","fictional-private-observation","plan"),
            (key,"d"*40,PREVIEW,"target","old","fictional-private-observation","plan"),
            (key,SOURCE,PREVIEW+1,"target","old","fictional-private-observation","plan"),
            (key,SOURCE,PREVIEW,"changed","old","fictional-private-observation","plan"),
            (key,SOURCE,PREVIEW,"target","changed","fictional-private-observation","plan"),
            (key,SOURCE,PREVIEW,"target","old","changed","plan"),
            (key,SOURCE,PREVIEW,"target","old","fictional-private-observation","changed"),
        ):
            other=observation_commitment(k,source,run,CLIENT,Fixture(target),Fixture(old),Fixture(observation),Fixture(plan))
            with self.assertRaises(ValueError):
                verify_commitment(actual,other)
        other_client=observation_commitment(key,SOURCE,PREVIEW,"aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            Fixture("target"),Fixture("old"),Fixture("fictional-private-observation"),Fixture("plan"))
        with self.assertRaises(ValueError):
            verify_commitment(actual,other_client)
        for invalid in ("","fictional","A"*64):
            with self.assertRaises(ValueError):
                derive_commitment_key(invalid)

if __name__=="__main__":
    unittest.main()
