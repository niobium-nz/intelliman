"""Pure fictional fail-closed tests. No GitHub/Azure client or secret storage."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest import TestCase

from edge_handoff_owner_binding import (
    MESSAGE, SECRET_NAME, REPOSITORY, REPOSITORY_ID, OwnerIdentity, PreviewBinding, SecretAbsence, SecretMetadata,
    match, private_fingerprint, reconcile_identity, verify_private_metadata_continuity,
)


def ident(i):
    return f"00000000-0000-4000-8000-{i:012x}"


def fixture(stage):
    sub = ident(2)
    scope = "/subscriptions/" + sub + "/resourcegroups/rg-intelliman-" + stage.lower() + "/providers/"
    owner = OwnerIdentity(ident(1), sub, ident(3), ident(4),
        scope + "microsoft.storage/storageaccounts/intellimanstd" + stage.lower(),
        scope + "microsoft.managedidentity/userassignedidentities/intelliman-edge-storage-" + stage.lower() + "-identity",
        ident(5), ident(6), "2026-01-01T00:00:00.1234567Z")
    binding = PreviewBinding(stage, "a" * 40, "b" * 64, "123456789", 1, "2026-01-02T00:00:00Z",
                             REPOSITORY, REPOSITORY_ID, "987654321" if stage == "TEST" else "987654322")
    return binding, owner


NOW = datetime(2026, 1, 2, 0, 12, tzinfo=timezone.utc)


class OwnerBindingTests(TestCase):
    def denied(self, fn):
        with self.assertRaisesRegex(ValueError, "^" + MESSAGE.replace(".", r"\.") + "$"):
            fn()

    def test_paired_same_immutable_owner_and_no_public_repr(self):
        seen = set()
        for stage in ("TEST", "PROD"):
            binding, owner = fixture(stage)
            expected = private_fingerprint(binding, owner)
            self.assertEqual(64, len(expected))
            seen.add(expected)
            match(binding, owner, expected, now=NOW)
            # Canonical Azure path casing and UUID casing are equivalent.
            canonical = replace(owner, storage_path=owner.storage_path.upper(), edge_path=owner.edge_path.upper(),
                                deployment_object=owner.deployment_object.upper())
            match(binding, canonical, expected, now=NOW)
            self.assertNotIn(owner.edge_path, repr(owner))
            self.assertNotIn(owner.deployment_object, repr(owner))
            self.assertNotIn(expected, repr(binding))
        self.assertEqual(2, len(seen))

    def test_every_identity_member_and_lifetime_is_bound(self):
        for stage in ("TEST", "PROD"):
            binding, owner = fixture(stage)
            expected = private_fingerprint(binding, owner)
            foreign_sub = ident(7)
            moved = replace(owner, subscription=foreign_sub,
                            storage_path=owner.storage_path.replace(owner.subscription, foreign_sub),
                            edge_path=owner.edge_path.replace(owner.subscription, foreign_sub))
            for changed in (replace(owner, tenant=ident(7)), moved,
                            replace(owner, deployment_client=ident(7)), replace(owner, deployment_object=ident(7)),
                            replace(owner, edge_client=ident(7)), replace(owner, edge_object=ident(7)),
                            replace(owner, edge_created_utc="2026-01-01T00:00:00.1234568Z")):
                self.denied(lambda: match(binding, changed, expected, now=NOW))
            for invalid in (replace(owner, tenant=" " + owner.tenant),
                            replace(owner, edge_object=owner.deployment_object),
                            replace(owner, storage_path=owner.storage_path + "-foreign"),
                            replace(owner, edge_path=owner.edge_path + "-foreign"),
                            replace(owner, edge_created_utc=None),
                            replace(owner, edge_created_utc="2026-01-02T00:00:00.1Z"),
                            replace(owner, edge_created_utc="2026-01-01T00:00:00.12345678Z")):
                self.denied(lambda: private_fingerprint(binding, invalid))
            zero = replace(owner, edge_created_utc="2026-01-01T00:00:00.1230000Z")
            short = replace(owner, edge_created_utc="2026-01-01T00:00:00.123Z")
            self.assertEqual(private_fingerprint(binding, zero), private_fingerprint(binding, short))
            crossed = fixture("PROD" if stage == "TEST" else "TEST")[1]
            self.denied(lambda: match(binding, crossed, expected, now=NOW))

    def test_preview_run_source_model_and_expiry_cannot_be_reused(self):
        binding, owner = fixture("PROD")
        expected = private_fingerprint(binding, owner)
        for changed in (replace(binding, source="c" * 40), replace(binding, model="d" * 64),
                        replace(binding, preview_run="123456788"), replace(binding, preview_created_utc="2026-01-02T00:01:00Z"),
                        replace(binding, environment_id="987654323")):
            self.denied(lambda: match(changed, owner, expected, now=NOW))
        self.denied(lambda: replace(binding, run_attempt=2))
        self.denied(lambda: replace(binding, run_attempt=True))
        self.denied(lambda: replace(binding, preview_run="01"))
        self.denied(lambda: replace(binding, environment="LOCAL"))
        self.denied(lambda: replace(binding, repository="other/intelliman"))
        self.denied(lambda: replace(binding, repository_id="1"))
        self.denied(lambda: replace(binding, environment_id="0"))
        self.denied(lambda: match(binding, owner, "", now=NOW))
        self.denied(lambda: match(binding, owner, expected.upper(), now=NOW))
        self.denied(lambda: match(binding, owner, expected, now=NOW - timedelta(minutes=13)))
        self.denied(lambda: match(binding, owner, expected, now=NOW + timedelta(minutes=48)))
        # This separate pure comparison is not fresh write admission.
        reconcile_identity(binding, owner, expected)
        self.denied(lambda: reconcile_identity(binding, replace(owner, edge_object=ident(8)), expected))

    def test_native_metadata_must_be_single_creation_and_unchanged(self):
        binding, _ = fixture("PROD")
        scope = (binding.repository, binding.repository_id, binding.environment, binding.environment_id)
        absent = SecretAbsence(*scope, SECRET_NAME, "2026-01-02T00:01:00Z")
        entry = SecretMetadata(*scope, SECRET_NAME, "2026-01-02T00:02:00Z",
                               "2026-01-02T00:02:00Z", "2026-01-02T00:03:00Z")
        after = replace(entry, observed_utc="2026-01-02T00:09:00Z")
        latest = replace(entry, observed_utc="2026-01-02T00:11:00Z")
        def verify(a, b, c, *, missing=absent, started="2026-01-02T00:05:00Z",
                   completed="2026-01-02T00:08:00Z", now=NOW):
            verify_private_metadata_continuity(binding, missing, a, b, c,
                job_started_utc=started, job_completed_utc=completed, now=now)
        verify(entry, after, latest)
        changed = replace(after, updated_utc="2026-01-02T00:07:00Z")
        recreated = SecretMetadata(*scope, SECRET_NAME, "2026-01-02T00:07:00Z", "2026-01-02T00:07:00Z", latest.observed_utc)
        self.denied(lambda: verify(entry, changed, latest))
        self.denied(lambda: verify(entry, after, recreated))
        self.denied(lambda: verify(entry, after, replace(latest, name="OTHER_SECRET")))
        self.denied(lambda: verify(entry, after, latest, missing=None))
        self.denied(lambda: verify(entry, after, latest, missing=replace(absent, observed_utc=entry.created_utc)))
        self.denied(lambda: verify(entry, after, latest, missing=replace(absent, repository_id="1")))
        self.denied(lambda: verify(entry, after, latest, missing=replace(absent, environment="TEST")))
        for field,value in (("repository","other/intelliman"),("repository_id","1"),("environment","TEST"),("environment_id","987654321")):
            self.denied(lambda: verify(entry, replace(after, **{field:value}), latest))
        stale = replace(entry, created_utc="2026-01-01T23:59:59Z", updated_utc="2026-01-01T23:59:59Z")
        self.denied(lambda: verify(stale, stale, stale))
        self.denied(lambda: verify(entry, after, latest, started=entry.created_utc))
        self.denied(lambda: verify(entry, after, latest, started="2026-01-02T00:13:00Z"))
        self.denied(lambda: verify(entry, after, latest, completed="2026-01-02T00:10:00Z"))
        self.denied(lambda: verify(entry, after, after))
        self.denied(lambda: verify(entry, after, None))
        self.denied(lambda: verify(entry, after, latest, now=NOW + timedelta(minutes=3)))
        self.denied(lambda: verify(entry, after, latest, now=NOW + timedelta(hours=1)))
        self.assertNotIn(entry.created_utc, repr(entry))
