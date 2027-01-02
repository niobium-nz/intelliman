"""Invented current role/source bootstrap; no real network, account or token."""
from contextlib import ExitStack
from dataclasses import replace
import unittest
from unittest.mock import patch

import independent_sender_catalog_bootstrap as boot
import independent_sender_catalog_caller as caller
import independent_sender_catalog_checkout as checkout
import independent_sender_catalog_transport as transport
import independent_sender_native_caller as native
from test_independent_sender_catalog_caller import Fiction, old, rows


class BootstrapTests(unittest.TestCase):
    def refuse(self,run):
        with self.assertRaisesRegex(ValueError,"^Independent protected TEST sender catalog bootstrap is unconfirmed[.]$") as exc:run()
        self.assertIsNone(exc.exception.__context__);self.assertIsNone(exc.exception.__cause__)

    def fixture(self,stack,*,pre=False,missing=False):
        f=Fiction(self);f.open(stack)
        if pre:
            for i,step in enumerate(f.old.job["steps"][1:]):
                step.update(status="in_progress" if i==0 else "queued",conclusion=None)
            if missing:del f.old.job["steps"][2:]
        def fixed(args,env,deadline):
            if args[0]==native._GIT:
                self.assertEqual(env,native._basic_env(str(f.home))|checkout._GIT_ENV)
                self.assertEqual(args[:5],(native._GIT,"--no-replace-objects","-c","core.untrackedCache=false","show"))
                self.assertEqual(len(args),6);f.calls.append("git-original")
                return {old.SHA+":"+native._WORKFLOW:old.BLOB,old.SHA+":"+checkout._RELEASE:old.RECORD}[args[-1]]
            return f.write_cli(args,env,deadline)
        stack.enter_context(patch.object(native,"_bounded_command",fixed));stack.enter_context(patch.object(boot,"_attempted",set()))
        return f

    def test_exact_prelogin_complete_or_unindexed_future_steps_no_azure_or_historical(self):
        for missing in (False,True):
            with ExitStack() as stack:
                f=self.fixture(stack,pre=True,missing=missing)
                result=boot._preflight(f.env)
                self.assertEqual(result,{"stage":"protected-source-preflight-complete","authority_verified":False})
                self.assertEqual(f.calls.count("checkout"),2);self.assertEqual(f.calls.count("git-original"),4)
                self.assertTrue(f.calls.count("native")>0)
                self.assertFalse(set(f.calls)&{"account","history","permission","arm","storage","table"})

    def test_wrong_prelogin_source_event_workflow_role_policy_or_step_refuse_no_login(self):
        for change in (lambda f:f.env.update(EXPECTED_CLIENT="0"*36),lambda f:f.env.update(GITHUB_RUN_ATTEMPT="2"),
                       lambda f:f.env.update(INTELLIMAN_SENDER_CATALOG_INTENT_SHA256="0"*64),
                       lambda f:f.event["inputs"].update(unexpected="invented"),
                       lambda f:f.old.latest["actor"].update(id=78),lambda f:setattr(f,"state","0"*40),
                       lambda f:f.old.job["steps"][0].update(conclusion="failure"),
                       lambda f:f.old.job["steps"][2].update(status="completed",conclusion="success"),
                       lambda f:f.old.job["steps"][3].update(status="in_progress"),
                       lambda f:f.old.routes["/environments/test/deployment-branch-policies"]["branch_policies"][0].update(name="other")):
            with ExitStack() as stack:
                f=self.fixture(stack,pre=True);change(f);f.write_event();self.refuse(lambda:boot._preflight(f.env))
                self.assertFalse(set(f.calls)&{"account","history","permission","arm","storage","table"})

    def test_final_prelogin_rehash_refuses_current_local_drift_after_native_admission(self):
        with ExitStack() as stack:
            f=self.fixture(stack,pre=True);original=f.meta
            def drift(path,token,deadline):
                value=original(path,token,deadline)
                if path=="/environments/test/deployment-branch-policies":f.state="0"*40
                return value
            stack.enter_context(patch.object(transport,"_native_metadata",drift))
            self.refuse(lambda:boot._preflight(f.env));self.assertEqual(f.calls.count("checkout"),2)
            self.assertFalse(set(f.calls)&{"account","history","permission","arm","storage","table"})

    def test_postlogin_exact_current_private_candidate_one_real_caller_seam(self):
        with ExitStack() as stack:
            f=self.fixture(stack);call=stack.enter_context(patch.object(caller,"_call",wraps=caller._call))
            result=boot._run(f.env);self.assertEqual(result._expected,f.expected);self.assertEqual(call.call_count,1)
            self.assertEqual(f.calls.count("history"),3);self.assertEqual(f.calls.count("table"),1)
            self.assertEqual(f.calls.count("storage"),1);self.assertEqual(f.calls.count("permission"),2)
            self.assertEqual(f.calls.count("checkout"),4)
            categorical=boot._categorical(result)
            self.assertEqual(categorical,{"stage":"private-catalog-candidate-derived",**{flag:False for flag in boot._FLAGS}})
            for value in (rows._ACCOUNT,rows._GROUP,rows._IDENTITY,rows._ADDRESS,old.SUB,"invented.storage.bearer"):
                self.assertNotIn(value,repr(categorical));self.assertNotIn(value,repr(result))
            self.refuse(lambda:boot._run(f.env));self.assertEqual(call.call_count,1);self.assertEqual(f.calls.count("table"),1)

    def test_postlogin_wrong_context_or_original_before_caller_no_azure_or_table(self):
        for change in (lambda f:f.old.job["steps"][2].update(conclusion="failure"),
                       lambda f:f.old.job["steps"][1].update(conclusion="skipped"),
                       lambda f:f.old.latest.update(run_attempt=2),
                       lambda f:f.old.routes["/actions/runs/22/approvals"].append({"invented":True}),
                       lambda f:setattr(f,"history",replace(f.history,status=403))):
            with ExitStack() as stack:
                f=self.fixture(stack);change(f)
                call=stack.enter_context(patch.object(caller,"_call",side_effect=AssertionError("must not invoke")))
                self.refuse(lambda:boot._run(f.env));call.assert_not_called()
                self.assertFalse(set(f.calls)&{"account","permission","arm","storage","table"})

    def test_late_current_event_drift_no_caller_and_no_positive_result(self):
        with ExitStack() as stack:
            f=self.fixture(stack);original=f.historical
            def drift(token,deadline):
                result=original(token,deadline);f.event["inputs"]["owner_intent_sha256"]="8"*64;f.write_event();return result
            stack.enter_context(patch.object(transport,"_historical",drift))
            call=stack.enter_context(patch.object(caller,"_call",side_effect=AssertionError("must not invoke")))
            self.refuse(lambda:boot._run(f.env));call.assert_not_called();self.assertEqual(f.calls.count("history"),1)

    def test_invalid_return_is_not_categorical_and_no_repeat(self):
        with ExitStack() as stack:
            f=self.fixture(stack);call=stack.enter_context(patch.object(caller,"_call",return_value={"private":"invented"}))
            self.refuse(lambda:boot._run(f.env));self.refuse(lambda:boot._run(f.env));self.assertEqual(call.call_count,1)
            self.refuse(lambda:boot._categorical({"private":"invented"}))

    def test_one_absolute_current_deadline_passed_and_expired_caller_refuses_before_source(self):
        import time
        with ExitStack() as stack:
            f=self.fixture(stack);call=stack.enter_context(patch.object(caller,"_call",wraps=caller._call))
            before=time.monotonic();boot._run(f.env);deadline=call.call_args.kwargs["deadline"]
            self.assertGreater(deadline,before+299);self.assertLess(deadline,time.monotonic()+300)
        with ExitStack() as stack:
            f=self.fixture(stack)
            with self.assertRaisesRegex(ValueError,"catalog caller is unconfirmed"):
                caller._call(f.expected,old.RECORD,f.env,deadline=time.monotonic()-1)
            self.assertEqual(f.calls,[])
