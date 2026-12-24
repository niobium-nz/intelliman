using System.Collections.Immutable;
using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Dashboard;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class OperatorDashboardTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
    private static readonly RecoveryActor Actor = new(Guid.NewGuid(), Guid.NewGuid());
    private static readonly string Receipt = new('e',64);

    private static (DashboardGrant Grant, DashboardQuery Query, DashboardEvidence Evidence) Fixture(SourceKind kind)
    {
        var source = new SourceIdentity(kind, "fixture-source");
        string key = $"{(int)kind}-{source.SourceId}";
        var sender = new RecoveryScope("TEST", RecoveryRole.Sender, "sender", [Actor], [key]);
        var reader = kind == SourceKind.WhatsApp
            ? new RecoveryScope("TEST", RecoveryRole.Reader, "reader", [Actor], [key]) : null;
        var grant = new DashboardGrant(sender, reader, source, "route");
        var command = DispatchPostCommand.Create("route", "v1", new(source, "provider-secret-id", Now, Now, "private fixture text", []),
            [new("one", "sender"), new("two", "sender")]);
        byte[] payload = JsonSerializer.SerializeToUtf8Bytes(command, JsonSerializerOptions.Web);
        var publication = PublicationIntentTransitions.Create(command, payload, Now);
        var plan = TargetDeliveryLedger.FreezePlan(command, "sender", [new string('a',64),new string('b',64)]);
        var targets = plan.Targets.Select(t => TargetDeliveryLedger.Initial(t) with { StoreETag = "fixture-target-etag" }).ToArray();
        var observation = new RecoveryJobObservation("TEST", publication, plan, [..targets], Now);
        return (grant, new("TEST", key, "route"),
            new(new("TEST", key, Now, true, null, kind == SourceKind.FacebookPage
                ? new() { Page = key, CompletedAt = Now } : null),
                new("TEST", HostRole.Dispatcher, "sender", Now, true, DashboardHostState.Running),
                new("TEST", HostRole.Edge, key, Now, true, DashboardHostState.Running),
                new("TEST", RecoveryRole.Sender, "sender", Now, true, RecoveryObservedSession.Working),
                new("TEST", RecoveryRole.Reader, "reader", Now, true, RecoveryObservedSession.AuthenticationNeeded),
                [new(observation, "fixture-publication-etag", payload)], true));
    }

    private sealed class FixtureReader(DashboardEvidence snapshot) : IDashboardEvidenceReader
    {
        public int Calls { get; private set; }
        public Task<DashboardEvidence> ReadAsync(DashboardGrant grant, DashboardQuery query, int maximumJobs, CancellationToken token)
        {
            Calls++;
            Assert.AreEqual(OperatorDashboard.MaximumJobs, maximumJobs);
            return Task.FromResult(snapshot);
        }
    }

    [TestMethod]
    public async Task FacebookSourceHasEdgeRoleWithoutWahaReaderAndNoContentDisclosure()
    {
        var f = Fixture(SourceKind.FacebookPage);
        var result = await new OperatorDashboard(new FixtureReader(f.Evidence)).ReadAsync(Actor, [f.Grant], f.Query, Now, default);
        Assert.AreEqual(DashboardHostState.Running, result.CloudDispatcher);
        Assert.AreEqual(DashboardHostState.Running, result.EdgeRoleSource);
        Assert.IsNull(result.Reader);
        Assert.AreEqual(Now, result.Source.LastPagePollCompletedAt);
        Assert.AreEqual(RecoveryJobState.Pending, result.Jobs.Single().Status.State);
        string wire = JsonSerializer.Serialize(result);
        Assert.IsFalse(wire.Contains("private fixture text", StringComparison.Ordinal));
        Assert.IsFalse(wire.Contains("provider-secret-id", StringComparison.Ordinal));
        Assert.IsFalse(wire.Contains("fixture-target-etag", StringComparison.Ordinal));
    }

    [TestMethod]
    public async Task ActorAndFilterAreDeniedBeforeReading()
    {
        var f = Fixture(SourceKind.WhatsApp);
        var reader = new FixtureReader(f.Evidence);
        var dashboard = new OperatorDashboard(reader);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => dashboard.ReadAsync(Actor with { SubjectId = Guid.NewGuid() }, [f.Grant], f.Query, Now, default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => dashboard.ReadAsync(Actor, [f.Grant], f.Query with { Environment = "PROD" }, Now, default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => dashboard.ReadAsync(Actor, [f.Grant], f.Query with { RouteId = "another" }, Now, default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => dashboard.ReadAsync(Actor, [f.Grant], f.Query with { SourceKey = "1-else" }, Now, default));
        Assert.AreEqual(0, reader.Calls);
    }

    [TestMethod]
    public async Task MixedTargetAcceptanceAndUncertaintyUseAuthoritativeRows()
    {
        var f = Fixture(SourceKind.WhatsApp);
        var entry = f.Evidence.Jobs.Single();
        var first = TargetDeliveryLedger.Admit(entry.Job.Targets[0], Now, "first").State;
        var second = TargetDeliveryLedger.Admit(entry.Job.Targets[1], Now, "second").State;
        var accepted = TargetDeliveryLedger.Acknowledge(first, first.Version, "first", Now, Receipt);
        var uncertain = TargetDeliveryLedger.MarkUncertain(second, second.Version, "second", Now);
        var snapshot = f.Evidence with { Jobs = [entry with { Job = entry.Job with { Targets = [accepted, uncertain] } }] };
        var dashboard = new OperatorDashboard(new FixtureReader(snapshot));
        var result = await dashboard.ReadAsync(Actor, [f.Grant], f.Query, Now, default);
        Assert.AreEqual(RecoveryObservedSession.AuthenticationNeeded, result.Reader);
        Assert.AreEqual(RecoveryJobState.Uncertain, result.Jobs.Single().Status.State);
        Assert.AreEqual(RecoveryJobState.ProviderAccepted, result.Jobs.Single().Targets[0].State);
        Assert.AreEqual(1, result.Jobs.Single().Targets[0].AcceptedOperations);
        Assert.AreEqual(RecoveryJobState.Uncertain, result.Jobs.Single().Targets[1].State);
        var selected = await dashboard.ReadAsync(Actor, [f.Grant], f.Query with { JobId = entry.Job.Plan!.JobId, TargetKey = uncertain.Target.TargetKey }, Now, default);
        Assert.AreEqual(uncertain.Target.TargetKey, selected.Jobs.Single().Targets.Single().TargetKey);
    }

    [TestMethod]
    public async Task MissingRowsAndStaleObservationsAreNotPendingOrHealthy()
    {
        var f = Fixture(SourceKind.WhatsApp);
        var entry = f.Evidence.Jobs.Single();
        var snapshot = f.Evidence with { Jobs = [entry with { Job = entry.Job with { Targets = [entry.Job.Targets[0]] } }] };
        var dashboard = new OperatorDashboard(new FixtureReader(snapshot));
        var partial = await dashboard.ReadAsync(Actor, [f.Grant], f.Query, Now, default);
        Assert.AreEqual(RecoveryJobState.Unavailable, partial.Jobs.Single().Status.State);
        Assert.AreEqual(RecoveryJobState.Unavailable, partial.Jobs.Single().Targets[1].State);
        Assert.IsNull(partial.Jobs.Single().Targets[1].AcceptedOperations);
        var stale = await dashboard.ReadAsync(Actor, [f.Grant], f.Query, Now.AddMinutes(1), default);
        Assert.AreEqual(DashboardHostState.Unavailable, stale.CloudDispatcher);
        Assert.AreEqual(DashboardHostState.Unavailable, stale.EdgeRoleSource);
        Assert.AreEqual(RecoveryObservedSession.Unavailable, stale.Reader);
        Assert.IsFalse(stale.Source.Available);
        Assert.IsEmpty(stale.Jobs.Single().Targets);
    }

    [TestMethod]
    public async Task MissingPayloadOmitsUnverifiedListingAndMismatchedRouteRejects()
    {
        var f = Fixture(SourceKind.WhatsApp);
        var entry = f.Evidence.Jobs.Single();
        var incomplete = new OperatorDashboard(new FixtureReader(f.Evidence with { Jobs = [entry with { PublicationPayload = null }] }));
        var result = await incomplete.ReadAsync(Actor, [f.Grant], f.Query, Now, default);
        Assert.IsEmpty(result.Jobs);
        Assert.IsFalse(result.JobListingComplete);
        var dashboard = new OperatorDashboard(new FixtureReader(f.Evidence));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => dashboard.ReadAsync(Actor, [f.Grant with { RouteId = "other" }], f.Query with { RouteId = "other" }, Now, default));
    }
}
