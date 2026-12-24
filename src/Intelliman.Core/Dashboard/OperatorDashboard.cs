using System.Collections.Immutable;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;
using Intelliman.Core.Preprocessing;

namespace Intelliman.Core.Dashboard;

// All grants and actors are supplied by the server's authenticated identity and routing
// authorization adapters, never deserialized from a dashboard query.
public sealed record DashboardGrant(RecoveryScope Sender, RecoveryScope? EdgeReader,
    SourceIdentity Source, string RouteId);
public sealed record DashboardQuery(string Environment, string SourceKey, string RouteId,
    string? JobId = null, string? TargetKey = null);
public enum DashboardHostState { Unavailable, Stopped, Starting, Running }
public sealed record DashboardHostObservation(string Environment, HostRole Role, string WorkloadKey,
    DateTimeOffset ObservedAt, bool IdentityVerified, DashboardHostState State);
public sealed record DashboardJobEvidence(RecoveryJobObservation Job, string? PublicationETag, byte[]? PublicationPayload);
public sealed record DashboardPreprocessEvidence(StoredPublicationIntent Input, byte[] Payload, DateTimeOffset ObservedAt);
public sealed record DashboardEvidence(RecoverySourceObservation? Source,
    DashboardHostObservation? CloudHost, DashboardHostObservation? EdgeHost,
    RecoverySessionObservation? SenderSession, RecoverySessionObservation? ReaderSession,
    ImmutableArray<DashboardJobEvidence> Jobs, bool JobListingComplete, bool SourceObservationListingComplete = false,
    ImmutableArray<DashboardPreprocessEvidence> PreprocessInputs = default);

// A bounded read of existing source/publication/target stores, and role-specific verified
// observations. Implementations must limit reads to this exact grant/query, not scan PROD
// when serving TEST. No writes or provider requests take place in this endpoint contract.
public interface IDashboardEvidenceReader
{
    Task<DashboardEvidence> ReadAsync(DashboardGrant grant, DashboardQuery query, int maximumJobs, CancellationToken token);
}

public sealed record DashboardTargetView(string TargetKey, string GroupAlias, RecoveryJobState State,
    int? AcceptedOperations, int OperationCount);
public enum DashboardJobStage { Dispatch, Preprocess }
public sealed record DashboardJobView(string JobId, RecoveryJobStatus Status, ImmutableArray<DashboardTargetView> Targets, DateTimeOffset? CapturedAt = null,
    DashboardJobStage Stage = DashboardJobStage.Dispatch);
public sealed record DashboardView(string Environment, string SourceKey, SourceKind SourceKind, string RouteId,
    RecoverySourceStatus Source, DashboardHostState CloudDispatcher, DashboardHostState EdgeRoleSource,
    RecoveryObservedSession Sender, RecoveryObservedSession? Reader,
    ImmutableArray<DashboardJobView> Jobs, bool JobListingComplete, bool SourceObservationListingComplete = false);

public sealed class OperatorDashboard(IDashboardEvidenceReader evidence)
{
    public const int MaximumJobs = 50;

    // Read-only endpoint handler contract. A real HTTP adapter must authenticate the
    // actor, load grants server-side and disable shared caches before invoking this.
    public async Task<DashboardView> ReadAsync(RecoveryActor actor, ImmutableArray<DashboardGrant> grants,
        DashboardQuery query, DateTimeOffset now, CancellationToken token)
    {
        ValidateQuery(query, now);
        if (grants.IsDefaultOrEmpty) throw new InvalidOperationException("Dashboard access denied.");
        var matches = grants.Where(g => g.Sender.Environment == query.Environment
            && Key(g.Source) == query.SourceKey && g.RouteId == query.RouteId).Take(2).ToArray();
        if (matches.Length != 1)
            throw new InvalidOperationException("Dashboard access denied.");
        DashboardGrant grant = matches[0];
        OperatorRecovery.Authorize(grant.Sender, actor);
        if (grant.Sender.Role != RecoveryRole.Sender || !grant.Sender.SourceKeys.Contains(query.SourceKey, StringComparer.Ordinal))
            throw new InvalidOperationException("Dashboard access denied.");
        bool whatsapp = grant.Source.Provider == SourceKind.WhatsApp;
        if (whatsapp && grant.EdgeReader is { } reader)
        {
            OperatorRecovery.Authorize(reader, actor);
            if (reader.Environment != query.Environment || reader.Role != RecoveryRole.Reader
                || !reader.SourceKeys.Contains(query.SourceKey, StringComparer.Ordinal))
                throw new InvalidOperationException("Dashboard access denied.");
        }
        else if (grant.EdgeReader != null)
            throw new InvalidOperationException("A Facebook Page does not have a WAHA reader.");

        DashboardEvidence read = await evidence.ReadAsync(grant, query, MaximumJobs, token);
        var inputs = read.PreprocessInputs.IsDefault ? ImmutableArray<DashboardPreprocessEvidence>.Empty : read.PreprocessInputs;
        if (read.Jobs.IsDefault || read.Jobs.Length + inputs.Length > MaximumJobs)
            throw new InvalidOperationException("Dashboard read exceeded its bound.");
        var views = ImmutableArray.CreateBuilder<DashboardJobView>();
        var seen = new HashSet<string>(StringComparer.Ordinal);
        bool complete = read.JobListingComplete;
        foreach (var row in read.Jobs)
        {
            var observation = row.Job;
            if (observation.Environment != query.Environment)
                throw new InvalidOperationException("Dashboard environment mismatch.");
            // A missing payload cannot verify route membership. Never disclose its identifier
            // from an unverified listing; instead mark the listing incomplete.
            if (observation.Publication == null || row.PublicationPayload == null)
            {
                complete = false;
                continue;
            }
            var publication = observation.Publication;
            if (publication.Source != query.SourceKey || string.IsNullOrWhiteSpace(row.PublicationETag) || row.PublicationETag == "*")
                throw new InvalidOperationException("Dashboard publication scope mismatch.");
            DispatchPostCommand command = PublicationIntentTransitions.Decode(publication, row.PublicationPayload);
            if (command.RouteId != query.RouteId || (query.JobId != null && command.JobId != query.JobId)
                || !seen.Add(command.JobId))
                throw new InvalidOperationException("Dashboard job scope mismatch.");

            RecoveryJobStatus status = OperatorRecovery.InspectJob(grant.Sender, actor, observation, now);
            ImmutableArray<DashboardTargetView> targets = [];
            if (observation.Plan is { } plan && OperatorRecovery.Fresh(observation.ObservedAt, now))
            {
                _ = TargetDeliveryLedger.ValidatePayload(plan, row.PublicationPayload);
                targets = [.. plan.Targets.Where(t => query.TargetKey == null || t.TargetKey == query.TargetKey)
                    .Select(t => ProjectTarget(t, observation.Targets.SingleOrDefault(s => s.Target.TargetKey == t.TargetKey), now))];
            }
            // For a selected target, no job-level or sibling counts are returned unless
            // the target belongs to the verified frozen job. A missing plan is unavailable.
            if (query.TargetKey != null && targets.IsEmpty)
            {
                complete = false;
                continue;
            }
            views.Add(new(command.JobId, status, targets, publication.CapturedAt));
        }
        foreach (var row in inputs)
        {
            var input = row.Input.Intent;
            var command = PreprocessSourceOutbox.Decode(input, row.Payload);
            if (input.Source != query.SourceKey || command.Original.Post.Source != grant.Source
                || command.Original.RouteId != query.RouteId || command.JobId != input.JobId
                || (query.JobId != null && command.JobId != query.JobId) || !seen.Add(command.JobId)
                || command.Original.Destinations.Any(d => d.AccountAlias != null && d.AccountAlias != grant.Sender.AccountAlias))
                throw new InvalidOperationException("Dashboard preprocess scope mismatch.");
            // No frozen target manifest yet. An input acknowledgement is never a
            // delivery receipt; a missing expected dispatch is unavailable.
            if (query.TargetKey != null) { complete = false; continue; }
            RecoveryJobState state = !OperatorRecovery.Fresh(row.ObservedAt, now) || input.State == PublicationIntent.Acknowledged
                ? RecoveryJobState.Unavailable
                : input.State == PublicationIntent.ActionRequired ? RecoveryJobState.ActionRequired
                : input.State == PublicationIntent.Publishing && input.ClaimExpiresAt > now ? RecoveryJobState.InFlight
                : RecoveryJobState.Pending;
            if (state == RecoveryJobState.Unavailable) complete = false;
            views.Add(new(command.JobId, new(state,0,0,0,0,0,row.ObservedAt), [],input.CapturedAt,DashboardJobStage.Preprocess));
        }
        if (query.JobId != null && views.Count == 0)
            complete = false;

        var source = read.Source == null ? new RecoverySourceStatus(false, null, null, null)
            : OperatorRecovery.InspectSource(grant.Sender, actor, read.Source, now);
        if (read.Source != null && (read.Source.SourceKey != query.SourceKey
            || (whatsapp && read.Source.LastPagePoll != null)))
            throw new InvalidOperationException("Dashboard source scope mismatch.");
        var edge = grant.EdgeReader;
        return new(query.Environment, query.SourceKey, grant.Source.Provider, query.RouteId, source,
            Host(read.CloudHost, query.Environment, grant.Sender.AccountAlias, HostRole.Dispatcher, now),
            Host(read.EdgeHost, query.Environment, query.SourceKey, HostRole.Edge, now),
            OperatorRecovery.InspectSession(grant.Sender, actor, read.SenderSession, now),
            whatsapp ? edge == null ? RecoveryObservedSession.Unavailable : OperatorRecovery.InspectSession(edge, actor, read.ReaderSession, now) : null,
            [..views.OrderByDescending(v=>v.CapturedAt).ThenBy(v=>v.JobId,StringComparer.Ordinal)], complete, read.SourceObservationListingComplete);
    }

    private static DashboardTargetView ProjectTarget(FrozenTarget target, TargetDeliveryState? state, DateTimeOffset now)
    {
        var result = state?.State switch
        {
            _ when state is not null && OperatorRecovery.TargetRequiresAction(state, now) => RecoveryJobState.ActionRequired,
            TargetState.Ready => RecoveryJobState.Pending,
            TargetState.Claimed when now >= state.ClaimExpiresAt => RecoveryJobState.Uncertain,
            TargetState.Claimed => RecoveryJobState.InFlight,
            TargetState.Uncertain => RecoveryJobState.Uncertain,
            TargetState.Complete => RecoveryJobState.ProviderAccepted,
            _ => RecoveryJobState.Unavailable
        };
        return new(target.TargetKey, target.GroupAlias, result, state?.Receipts.Length, target.Operations.Length);
    }

    private static DashboardHostState Host(DashboardHostObservation? observed, string environment, string workloadKey,
        HostRole role, DateTimeOffset now)
        => observed is { IdentityVerified: true } && observed.Environment == environment
            && observed.Role == role && observed.WorkloadKey == workloadKey
            && OperatorRecovery.Fresh(observed.ObservedAt, now) && Enum.IsDefined(observed.State)
                ? observed.State : DashboardHostState.Unavailable;

    private static string Key(SourceIdentity source) => $"{(int)source.Provider}-{source.SourceId}";

    private static void ValidateQuery(DashboardQuery query, DateTimeOffset now)
    {
        if (!(query.SourceKey.StartsWith("1-", StringComparison.Ordinal) || query.SourceKey.StartsWith("2-", StringComparison.Ordinal)))
            throw new InvalidOperationException("Invalid dashboard source filter.");
        SourceIdentity.RequireAlias(query.SourceKey[2..]);
        SourceIdentity.RequireAlias(query.RouteId);
        if (query.Environment is not ("TEST" or "PROD") || now.Offset != TimeSpan.Zero
            || (query.JobId != null && !Digest(query.JobId))
            || (query.TargetKey != null && (query.JobId == null || !Digest(query.TargetKey))))
            throw new InvalidOperationException("Invalid dashboard filter.");
    }

    private static bool Digest(string value) => value.Length == 64 && value.All(char.IsAsciiHexDigitLower);
}
