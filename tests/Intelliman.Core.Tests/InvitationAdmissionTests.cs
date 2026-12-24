using System.Text.Json;
using Intelliman.Contracts.Invitations;
using Intelliman.Core.Invitations;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class InvitationAdmissionTests
{
    // NANP fictional 555-0100 through 555-0199 range; never sent to a provider.
    private const string Fictional = "+12025550100";
    private static readonly DateTimeOffset Now = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
    private static readonly string BindingDigest = new('a', 64);
    private static readonly string LinkDigest = new('b', 64);
    private static readonly InviteBinding Binding = new("sender", "group", BindingDigest, LinkDigest, true, InviteMode.ExistingLink);
    private static readonly InvitationPolicy Policy = new("TEST", [Binding], [("producer", "sender", "group")], Enabled: true);

    private static InvitationAdmission Admission() => new(new byte[32], "fixture-key-v1");
    private static InviteWhatsAppGroupMemberCommand Command(string? account = null, Guid? id = null, string phone = Fictional)
        => new(1, id ?? Guid.NewGuid(), phone, "group", account, Now, Now.AddMinutes(10));

    private static InvitationConsent Consent(InvitationAdmission admission, InviteWhatsAppGroupMemberCommand command)
        => new("TEST", "producer", admission.RecipientCommitment("TEST", command), BindingDigest, new string('c', 64),
            Now, Now.AddMinutes(5), true, true, false);

    private static InvitationRuntimeProof Proof(InvitationConsent consent)
        => new("TEST", "sender", BindingDigest, LinkDigest, consent.RecipientCommitment, Now, true, true, InviteContactState.VerifiedNonMember);

    [TestMethod]
    public void StrictOneNumberOneAliasWireRejectsExtraFieldsAndDuplicateKeys()
    {
        var c = Command("sender");
        byte[] bytes = JsonSerializer.SerializeToUtf8Bytes(c, JsonSerializerOptions.Web);
        var decoded = InviteWhatsAppGroupMemberCommand.Decode(bytes);
        Assert.AreEqual(c.CommandId, decoded.CommandId);
        Assert.AreEqual(Fictional, decoded.MobileNumber);
        Assert.AreEqual("invitewhatsappgroupmembercommand",
            typeof(InviteWhatsAppGroupMemberCommand).GetField(nameof(InviteWhatsAppGroupMemberCommand.Queue))!.GetRawConstantValue());
        Assert.IsFalse(c.ToString().Contains(Fictional, StringComparison.Ordinal));
        string text = System.Text.Encoding.UTF8.GetString(bytes);
        foreach (string extra in new[] { ",\"message\":\"free-form\"", ",\"groupId\":\"123@g.us\"", ",\"mobileNumber\":\"+12025550101\"", ",\"numbers\":[]", ",\"inviteUrl\":\"https://example.invalid\"" })
        {
            Assert.ThrowsExactly<InvalidDataException>(() => InviteWhatsAppGroupMemberCommand.Decode(System.Text.Encoding.UTF8.GetBytes(text[..^1] + extra + "}")));
        }
        foreach (string invalid in new[] { "2025550100", "+0123456789", "+1202 5550100", "+123", "+1234567890123456" })
            Assert.ThrowsExactly<ArgumentException>(() => Command(phone: invalid));
        Assert.ThrowsExactly<ArgumentException>(() => new InviteWhatsAppGroupMemberCommand(1, Guid.NewGuid(), Fictional, "123@g.us", null, Now, Now.AddMinutes(1)));
    }

    [TestMethod]
    public void DisabledUnauthorizedOptOutAndAmbiguousAliasRefuse()
    {
        var admission = Admission();
        var command = Command();
        var consent = Consent(admission, command);
        Assert.AreEqual(InviteState.Disabled, admission.Capture(Policy with { Enabled = false }, "producer", command, consent, Now).State);
        Assert.AreEqual(InviteState.Unauthorized, admission.Capture(Policy, "other", command, consent, Now).State);
        Assert.AreEqual(InviteState.Unauthorized, admission.Capture(Policy, "producer", command, consent with { ExplicitConsent = false }, Now).State);
        Assert.AreEqual(InviteState.OptedOut, admission.Capture(Policy, "producer", command, consent with { OptedOut = true, ExplicitConsent = false }, Now).State);
        var multi = Policy with { Bindings = [Binding, Binding with { AccountAlias = "other", Enabled = false }] };
        Assert.AreEqual(InviteState.Ambiguous, admission.Capture(multi, "producer", command, consent, Now).State);
        Assert.AreEqual(InviteState.Ready, admission.Capture(multi, "producer", Command("sender"), consent, Now).State);
    }

    [TestMethod]
    public void MissingVerifiedConsentTimeCannotAuthorizeCaptureOrClaim()
    {
        var admission=Admission();var command=Command();var consent=Consent(admission,command);
        var missing=consent with {VerifiedAt=default};
        Assert.AreEqual(InviteState.Unauthorized,admission.Capture(Policy,"producer",command,missing,Now).State);
        var ready=admission.Capture(Policy,"producer",command,consent,Now);
        Assert.AreEqual(InviteState.Unauthorized,admission.Prepare(ready,ready.Version,Policy,"producer",command,missing,Proof(consent),Now).State);
    }

    [TestMethod]
    public void RepointedBindingAndStaleOrRevokedPermissionNeverClaim()
    {
        var admission = Admission();
        var c = Command();
        var consent = Consent(admission, c);
        var start = admission.Capture(Policy, "producer", c, consent, Now);
        Assert.AreEqual(InviteState.Repointed, admission.Prepare(start, 0, Policy with { Bindings = [Binding with { BindingDigest = new string('d', 64) }] },
            "producer", c, consent, Proof(consent), Now).State);
        Assert.AreEqual(InviteState.PolicyRefused, admission.Prepare(start, 0, Policy, "producer", c, consent,
            Proof(consent) with { CanInvite = false }, Now).State);
        Assert.AreEqual(InviteState.PolicyRefused, admission.Prepare(start, 0, Policy, "producer", c, consent,
            Proof(consent), Now.AddSeconds(30)).State);
        Assert.AreEqual(InviteState.Expired, admission.Prepare(start, 0, Policy, "producer", c, consent,
            Proof(consent), Now.AddMinutes(5)).State);
        Assert.AreEqual(InviteState.Unauthorized, admission.Prepare(start, 0, Policy, "producer", c,
            consent with { ConsentReference = new string('d', 64) }, Proof(consent), Now).State);
    }

    [TestMethod]
    public void InvalidContactExistingMemberUnsupportedNativeAndPreflightDeferral()
    {
        var admission = Admission();
        var c = Command();
        var consent = Consent(admission, c);
        var initial = admission.Capture(Policy, "producer", c, consent, Now);
        Assert.AreEqual(InviteState.AlreadyMember, admission.Prepare(initial, 0, Policy, "producer", c, consent,
            Proof(consent) with { Contact = InviteContactState.VerifiedMember }, Now).State);
        Assert.AreEqual(InviteState.InvalidContact, admission.Prepare(initial, 0, Policy, "producer", c, consent,
            Proof(consent) with { Contact = InviteContactState.Invalid }, Now).State);
        Assert.AreEqual(InviteState.PolicyRefused, admission.Capture(Policy with { Bindings = [Binding with { Mode = InviteMode.NativeRecipientInvite }] },
            "producer", c, consent, Now).State);
        var a = admission.Prepare(initial, 0, Policy, "producer", c, consent, null, Now);
        var b = admission.Prepare(a, a.Version, Policy, "producer", c, consent, null, Now);
        var terminal = admission.Prepare(b, b.Version, Policy, "producer", c, consent, null, Now);
        Assert.AreEqual(InviteState.Unknown, terminal.State);
        Assert.AreEqual(0, terminal.Attempts);
    }

    [TestMethod]
    public void AcceptedMeansProviderAcceptanceOnlyAndUnknownNeverReclaims()
    {
        var admission = Admission();
        var c = Command();
        var consent = Consent(admission, c);
        var initial = admission.Capture(Policy, "producer", c, consent, Now);
        var claimed = admission.Prepare(initial, 0, Policy, "producer", c, consent, Proof(consent), Now);
        InvitationAdmission.RequireSubmission(claimed, Now);
        Assert.ThrowsExactly<InvalidOperationException>(() => InvitationAdmission.RequireSubmission(claimed, Now.AddSeconds(30)));
        var accepted = InvitationAdmission.Record(claimed, claimed.Version, new(InviteProviderDecision.Accepted, new string('e', 64)));
        Assert.AreEqual(InviteState.Accepted, accepted.State);
        var unknown = InvitationAdmission.Record(claimed, claimed.Version, new(InviteProviderDecision.Unknown, null));
        Assert.AreEqual(InviteState.Unknown, unknown.State);
        Assert.ThrowsExactly<InvalidOperationException>(() => admission.Prepare(unknown, unknown.Version, Policy, "producer", c, consent, Proof(consent), Now));
        Assert.ThrowsExactly<InvalidOperationException>(() => InvitationAdmission.Record(claimed, 0, new(InviteProviderDecision.Accepted, new string('e',64))));
        Assert.IsFalse(JsonSerializer.Serialize(unknown).Contains(Fictional, StringComparison.Ordinal));
        Assert.IsFalse(unknown.ToString().Contains(Fictional, StringComparison.Ordinal));
        Assert.ThrowsExactly<InvalidOperationException>(() => admission.RequireSameCommand(unknown, "TEST", "producer", Command(id: c.CommandId, phone: "+12025550101")));
    }

    private sealed class Store : IInvitationAuditStore
    {
        private readonly object gate = new();
        private readonly Dictionary<(string, Guid), InvitationAudit> rows = [];
        private readonly Dictionary<(DateTimeOffset, string), int> producer = [];
        private readonly Dictionary<(DateTimeOffset, string), int> groups = [];
        public int Reservations { get; private set; }
        public bool LoseReserveResponse;
        public bool OverlapReservations;
        private int arrivals, versions;
        private InvitationAudit Stamp(InvitationAudit value) => value with { StoreETag = "fixture-" + (++versions) };
        private readonly TaskCompletionSource both = new(TaskCreationOptions.RunContinuationsAsynchronously);

        public Task<InvitationAudit?> ReadAsync(string environment, Guid commandId, CancellationToken token)
        { lock (gate) return Task.FromResult(rows.GetValueOrDefault((environment, commandId))); }

        public Task<bool> TryCreateAsync(InvitationAudit initial, CancellationToken token)
        { lock (gate) return Task.FromResult(rows.TryAdd((initial.Environment, initial.CommandId), Stamp(initial))); }

        public Task<bool> TryReplaceAsync(InvitationAudit expected, InvitationAudit replacement, CancellationToken token)
        {
            lock (gate)
            {
                var key = (expected.Environment, expected.CommandId);
                if (rows.GetValueOrDefault(key) != expected) return Task.FromResult(false);
                rows[key] = Stamp(replacement);
                return Task.FromResult(true);
            }
        }

        public async Task<InviteReserveStatus> TryReserveAsync(InvitationAudit expected, InvitationAudit claimed,
            DateTimeOffset utcHour, int producerLimit, int groupLimit, CancellationToken token)
        {
            if (OverlapReservations)
            {
                if (Interlocked.Increment(ref arrivals) == 2)
                {
                    OverlapReservations = false;
                    both.TrySetResult();
                }
                await both.Task.WaitAsync(TimeSpan.FromSeconds(5), token);
            }
            lock (gate)
            {
                var key = (expected.Environment, expected.CommandId);
                if (rows.GetValueOrDefault(key) != expected) return InviteReserveStatus.Conflict;
                var p = (utcHour, expected.Producer);
                var g = (utcHour, expected.Binding!.BindingDigest);
                if (producer.GetValueOrDefault(p) >= producerLimit || groups.GetValueOrDefault(g) >= groupLimit)
                    return InviteReserveStatus.RateLimited;
                producer[p] = producer.GetValueOrDefault(p) + 1;
                groups[g] = groups.GetValueOrDefault(g) + 1;
                rows[key] = Stamp(claimed);
                Reservations++;
                if (LoseReserveResponse) { LoseReserveResponse = false; throw new IOException("synthetic lost durable response"); }
                return InviteReserveStatus.Reserved;
            }
        }
    }

    [TestMethod]
    public async Task DuplicateRedeliveryAndQuotaAllowOnlyOneDurableClaim()
    {
        var admission = Admission();
        var store = new Store();
        var coordinator = new InvitationCoordinator(admission, store);
        var limited = Policy with { ProducerHourlyLimit = 1, GroupHourlyLimit = 1 };
        var c = Command();
        var consent = Consent(admission, c);
        _ = await coordinator.CaptureAsync(limited, "producer", c, consent, Now, CancellationToken.None);
        store.OverlapReservations = true;
        var winners = await Task.WhenAll(coordinator.TryClaimAsync(limited, "producer", c, consent, Proof(consent), Now, CancellationToken.None),
            coordinator.TryClaimAsync(limited, "producer", c, consent, Proof(consent), Now, CancellationToken.None));
        Assert.AreEqual(1, winners.Count(x => x != null));
        Assert.AreEqual(1, store.Reservations);
        var replay = await coordinator.CaptureAsync(limited, "producer", c, consent, Now, CancellationToken.None);
        Assert.AreEqual(InviteState.Submitting, replay.State);
        Assert.IsNull(await coordinator.TryClaimAsync(limited, "producer", c, consent, Proof(consent), Now, CancellationToken.None));
        var c2 = Command();
        var consent2 = Consent(admission, c2);
        _ = await coordinator.CaptureAsync(limited, "producer", c2, consent2, Now, CancellationToken.None);
        Assert.IsNull(await coordinator.TryClaimAsync(limited, "producer", c2, consent2, Proof(consent2), Now, CancellationToken.None));
        Assert.AreEqual(1, store.Reservations);
        Assert.AreEqual(InviteState.RateLimited, (await store.ReadAsync("TEST", c2.CommandId, CancellationToken.None))!.State);
    }

    [TestMethod]
    public async Task AmbiguousDurableReservationCannotCreateFreshAuthorityAfterRestart()
    {
        var admission = Admission();
        var store = new Store { LoseReserveResponse = true };
        var c = Command();
        var consent = Consent(admission, c);
        var coordinator = new InvitationCoordinator(admission, store);
        _ = await coordinator.CaptureAsync(Policy, "producer", c, consent, Now, CancellationToken.None);
        await Assert.ThrowsAsync<IOException>(() => coordinator.TryClaimAsync(Policy, "producer", c, consent, Proof(consent), Now, CancellationToken.None));
        var restarted = new InvitationCoordinator(Admission(), store);
        Assert.IsNull(await restarted.TryClaimAsync(Policy, "producer", c, consent, Proof(consent), Now, CancellationToken.None));
        var retained = (await store.ReadAsync("TEST", c.CommandId, CancellationToken.None))!;
        Assert.AreEqual(InviteState.Submitting, retained.State);
        Assert.AreEqual(1, retained.Attempts);
        Assert.AreEqual(1, store.Reservations);
        var terminal = InvitationAdmission.Record(retained, retained.Version, new(InviteProviderDecision.Unknown, null));
        Assert.IsTrue(await store.TryReplaceAsync(retained, terminal, CancellationToken.None));
        Assert.IsNull(await restarted.TryClaimAsync(Policy, "producer", c, consent, Proof(consent), Now, CancellationToken.None));
    }
}
