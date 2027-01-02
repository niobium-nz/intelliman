"""Invented private file descriptors only; no actual sender custody or inputs."""
from contextlib import contextmanager
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
import os
import stat
import tempfile
import unittest
from unittest.mock import patch

import independent_sender_policy_source as source
from test_independent_sender_policy_receipts import _inputs, _json, _BINDING, _POLICY


def _epoch(path):
    # Independent invented expectation, not calculated by the producer.
    s = path.stat()
    return source._FileEpoch(s.st_dev, s.st_ino, s.st_mode, s.st_uid, s.st_size,
                             s.st_nlink, s.st_mtime_ns, s.st_ctime_ns)


@contextmanager
def _fixture(inputs=None):
    c, custody, b, p = _inputs() if inputs is None else inputs
    with tempfile.TemporaryDirectory(prefix="invented-policy-source-") as folder:
        bp, pp = Path(folder) / "binding.json", Path(folder) / "policy.json"
        for path, raw, mode in ((bp, b, 0o600), (pp, p, 0o400)):
            path.write_bytes(raw)
            path.chmod(mode)
        bf = os.open(bp, os.O_RDONLY)
        try:
            pf = os.open(pp, os.O_RDONLY)
            try:
                owner = "1" * 64
                expected = source._PolicySourceExpectation(c, owner, os.geteuid(),
                    source._ExpectedFileSource("binding", "2" * 64, _epoch(bp)),
                    source._ExpectedFileSource("policy", "3" * 64, _epoch(pp)))
                supplied = source._BorrowedPolicySources(c.selection, c.observation_identity_sha256, owner,
                    source._BorrowedFile("binding", "2" * 64, bf),
                    source._BorrowedFile("policy", "3" * 64, pf))
                yield expected, custody, supplied, bp, pp, b, p
            finally:
                os.close(pf)
        finally:
            os.close(bf)


class IndependentSenderPolicySourceTests(unittest.TestCase):
    def refuse(self, expected, custody, supplied):
        with self.assertRaises(ValueError) as caught:
            source._capture(expected, custody, supplied)
        self.assertEqual(str(caught.exception), source._FAILURE)
        self.assertIsNone(caught.exception.__cause__)
        self.assertIsNone(caught.exception.__context__)

    def test_exact_original_pair_borrowed_offsets_unchanged_and_no_authority(self):
        with _fixture(_inputs(binding_bytes=_json(_BINDING)+b" \n",
                              policy_bytes=_json(_POLICY)+b"\n")) as (e, c, s, bp, pp, b, p):
            bf, pf = s.binding.descriptor, s.policy.descriptor
            os.lseek(bf, 11, os.SEEK_SET)
            os.lseek(pf, 17, os.SEEK_SET)
            with patch("builtins.open", side_effect=AssertionError("no path open")), \
                 patch.object(source.os, "open", side_effect=AssertionError("no fd creation")), \
                 patch.object(source.os, "close", side_effect=AssertionError("no fd closure")), \
                 patch.object(source.os, "read", side_effect=AssertionError("no offset read")), \
                 patch.object(source.os, "lseek", side_effect=AssertionError("no offset mutation")):
                got = source._capture(e, c, s)
            self.assertEqual((got.binding.raw, got.policy.raw), (b, p))
            self.assertEqual((got.binding.length, got.policy.length), (len(b), len(p)))
            self.assertEqual((got.binding.sha256, got.policy.sha256), (e.context.binding_pin.sha256, e.context.policy_pin.sha256))
            self.assertEqual(got.receipts.binding_reference_sha256, c.binding_reference_sha256)
            self.assertEqual(got.receipts.policy_reference_sha256, c.policy_reference_sha256)
            self.assertEqual(os.lseek(bf, 0, os.SEEK_CUR), 11)
            self.assertEqual(os.lseek(pf, 0, os.SEEK_CUR), 17)
            self.assertEqual(os.fstat(bf).st_ino, bp.stat().st_ino)
            self.assertEqual(os.fstat(pf).st_ino, pp.stat().st_ino)
            self.assertEqual(got, source._capture(e, c, s))
            self.assertNotEqual(got.binding.source_observation_sha256, got.policy.source_observation_sha256)
            for name in ("actual_approval_verified", "actual_custody_verified", "actual_provenance_verified",
                         "actual_currentness_verified", "actual_continuity_verified", "authority_verified"):
                self.assertIs(getattr(got, name), False)
            self.assertFalse(hasattr(got, "finish"))
            for text in ("fictional-sender", "fictional-north", "111222333@g.us",
                         "invented-page", "fictional-routing-1", str(bp), str(pp)):
                self.assertNotIn(text, repr(got))
            with self.assertRaises(FrozenInstanceError):
                got.binding.length = 0

    def test_distinct_independent_role_source_and_custodian_references(self):
        with _fixture() as (e,c,s,*_):
            with patch.object(source.os,"pread") as read:
                for other in (
                        replace(s, custodian_reference_sha256="4"*64),
                        replace(s, observation_identity_sha256="4"*64),
                        replace(s, selection=replace(s.selection, role="monitor")),
                        replace(s, binding=replace(s.binding, role="policy")),
                        replace(s, policy=replace(s.policy, source_reference_sha256="4"*64)),
                        replace(s, policy=replace(s.policy, descriptor=s.binding.descriptor)),
                        replace(s, binding=replace(s.binding, descriptor=True))):
                    self.refuse(e,c,other)
                for other in (
                        replace(e, holder_uid=e.holder_uid+1),
                        replace(e, holder_uid=True),
                        replace(e, binding=replace(e.binding, role="monitor")),
                        replace(e, policy=replace(e.policy, epoch=e.binding.epoch)),
                        replace(e, binding=replace(e.binding, epoch=replace(e.binding.epoch,links=True))),
                        replace(e, binding=replace(e.binding, epoch=replace(e.binding.epoch,device=True)))):
                    self.refuse(other,c,s)
                self.refuse(e,replace(c, approved_custody_reference_sha256="4"*64),s)
                # Matching supplied/expected source refs do not permit a
                # shared source identity or taking a receipt role's pin.
                for ref in (e.binding.source_reference_sha256, c.policy_reference_sha256,
                            e.context.policy_pin.sha256, e.custodian_reference_sha256):
                    self.refuse(replace(e,policy=replace(e.policy,source_reference_sha256=ref)),c,
                                replace(s,policy=replace(s.policy,source_reference_sha256=ref)))
                read.assert_not_called()

    def test_swapped_and_alias_fd_cannot_satisfy_distinct_file_epochs(self):
        with _fixture() as (e,c,s,*_):
            with patch.object(source.os,"pread") as read:
                self.refuse(e,c,replace(s,binding=replace(s.binding,descriptor=s.policy.descriptor),
                                        policy=replace(s.policy,descriptor=s.binding.descriptor)))
                dup=os.dup(s.binding.descriptor)
                try:
                    self.refuse(e,c,replace(s,policy=replace(s.policy,descriptor=dup)))
                finally:
                    os.close(dup)
                read.assert_not_called()

    def test_flags_and_nonregular_descriptors_refuse_before_reading_first_body(self):
        with _fixture() as (e,c,s,bp,pp,*_):
            write_fd=os.open(bp,os.O_RDWR)
            dir_fd=os.open(pp.parent,os.O_RDONLY)
            pipe_r,pipe_w=os.pipe()
            closed=os.dup(s.policy.descriptor); os.close(closed)
            extras=[write_fd,dir_fd,pipe_r]
            try:
                if hasattr(os,"O_PATH"):
                    extras.append(os.open(pp,os.O_PATH))
                with patch.object(source.os,"pread") as read:
                    for fd in [*extras,closed,-1]:
                        self.refuse(e,c,replace(s,policy=replace(s.policy,descriptor=fd)))
                    # A writable handle to the exact expected binding inode
                    # still refuses even though its fstat matches.
                    self.refuse(e,c,replace(s,binding=replace(s.binding,descriptor=write_fd)))
                    read.assert_not_called()
            finally:
                for fd in [*extras,pipe_w]:
                    os.close(fd)

    def test_private_regular_single_link_expected_metadata_not_just_current_stat(self):
        with _fixture() as (e,c,s,bp,pp,*_):
            with patch.object(source.os,"pread") as read:
                original=e.binding
                bp.chmod(0o644)
                self.refuse(e,c,s)
                self.refuse(replace(e,binding=replace(original,epoch=_epoch(bp))),c,s)
                bp.chmod(0o600)
                link=bp.parent/"invented-alias"
                os.link(bp,link)
                self.refuse(replace(e,binding=replace(original,epoch=_epoch(bp))),c,s)
                link.unlink()
                self.refuse(replace(e,binding=replace(original,epoch=replace(_epoch(bp),mode=stat.S_IFREG|0o4600))),c,s)
                self.refuse(e,c,s) # ctime changed despite restoring mode
                read.assert_not_called()

    def test_scope_raw_pin_and_size_mismatch_before_descriptor_reads_or_parser(self):
        with _fixture() as (e,c,s,*_):
            for size in (0, True, 65537, e.binding.epoch.size+1):
                with patch.object(source.os,"pread") as read:
                    altered=replace(e.context,binding_pin=replace(e.context.binding_pin,length=size))
                    self.refuse(replace(e,context=altered),c,s)
                    read.assert_not_called()
            with patch.object(source,"_assemble") as assemble:
                self.refuse(replace(e, context=replace(e.context, binding_pin=replace(e.context.binding_pin,sha256="9"*64))),c,s)
                assemble.assert_not_called()

    def test_bounded_positional_reads_and_explicit_eof(self):
        raw=_json(_POLICY)
        raw += b" "*(65536-len(raw))
        with _fixture(_inputs(policy_bytes=raw)) as (e,c,s,*_):
            real=os.pread
            recorded=[]
            def pread(fd,length,offset):
                recorded.append((fd,length,offset))
                return real(fd,length,offset)
            with patch.object(source.os,"pread",side_effect=pread):
                got=source._capture(e,c,s)
            self.assertEqual(got.policy.raw, raw)
            self.assertTrue(all(0<n<=4096 for _,n,_ in recorded))
            self.assertIn((s.policy.descriptor,1,65536),recorded)
            self.assertIn((s.binding.descriptor,1,e.binding.epoch.size),recorded)

    def test_truncation_extra_byte_and_read_error_refuse_without_raw_parser_error(self):
        with _fixture() as (e,c,s,*_):
            real=os.pread
            def early(fd,length,offset):
                return b"" if fd==s.policy.descriptor and offset==0 else real(fd,length,offset)
            def extra(fd,length,offset):
                return b"x" if fd==s.policy.descriptor and offset==e.policy.epoch.size else real(fd,length,offset)
            for read in (early,extra,lambda *_: (_ for _ in ()).throw(OSError("invented private value"))):
                with patch.object(source.os,"pread",side_effect=read),patch.object(source,"_assemble") as assemble:
                    self.refuse(e,c,s)
                    assemble.assert_not_called()

    def test_epoch_drift_during_pair_read_refuses_even_after_original_bytes_restored(self):
        with _fixture() as (e,c,s,bp,pp,b,p):
            real=os.pread
            changed=False
            def read(fd,length,offset):
                nonlocal changed
                result=real(fd,length,offset)
                if not changed and fd==s.binding.descriptor:
                    changed=True
                    bp.write_bytes(b)
                    os.utime(bp,ns=(e.binding.epoch.mtime_ns,e.binding.epoch.mtime_ns+1000000))
                return result
            with patch.object(source.os,"pread",side_effect=read),patch.object(source,"_assemble") as assemble:
                self.refuse(e,c,s)
                assemble.assert_not_called()

    def test_epoch_drift_after_existing_policy_assembly_refuses(self):
        with _fixture() as (e,c,s,bp,pp,b,p):
            original=source._assemble
            def assemble(*args):
                result=original(*args)
                bp.chmod(0o400)
                return result
            with patch.object(source,"_assemble",side_effect=assemble):
                self.refuse(e,c,s)

    def test_existing_policy_validation_and_sanitized_failure_still_apply(self):
        bad=_json(_POLICY).replace(b'invented-page',b'invented-private-\xff')
        with _fixture(_inputs(policy_bytes=bad)) as (e,c,s,*_):
            self.refuse(e,c,s)
        changed={**_POLICY,"monitorSources":[]}
        with _fixture(_inputs(policy=changed)) as (e,c,s,*_):
            self.refuse(e,c,s)


if __name__ == "__main__":
    unittest.main()
