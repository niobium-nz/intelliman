using System.Collections.Immutable;
using Azure.Data.Tables;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Preprocessing;
using Intelliman.Core.Dashboard;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;
using Niobium;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Dashboard;

// Independently attested role-specific evidence only. A missing monitor or
// host observation stays unavailable; dashboard refresh never calls WAHA.
internal interface IDashboardObservedStatusReader
{
    Task<RecoverySessionObservation?> SessionAsync(RecoveryScope scope,CancellationToken token);
    Task<DashboardHostObservation?> HostAsync(string environment,HostRole role,string workloadKey,CancellationToken token);
}

internal sealed class StoredDashboardStatusReader(ISessionNoticeStore store) : IDashboardObservedStatusReader
{
    public async Task<RecoverySessionObservation?> SessionAsync(RecoveryScope scope,CancellationToken token)
    {
        var monitor = await store.ReadMonitorAsync(scope,token);
        if (monitor == null || monitor.Environment != scope.Environment || monitor.Role != scope.Role
            || monitor.AccountAlias != scope.AccountAlias || string.IsNullOrWhiteSpace(monitor.StoreETag) || monitor.StoreETag == "*"
            || monitor.LastObservedAt is not { Offset: var offset } || offset != TimeSpan.Zero
            || !Enum.IsDefined(monitor.LastObservedState)) return null;
        // SessionNotifications.Observe persists Unavailable when owning identity
        // was not verified. It never promotes an unavailable read to Working.
        return new(scope.Environment,scope.Role,scope.AccountAlias,monitor.LastObservedAt.Value,
            monitor.LastObservedState != RecoveryObservedSession.Unavailable,monitor.LastObservedState);
    }

    public Task<DashboardHostObservation?> HostAsync(string environment,HostRole role,string workloadKey,CancellationToken token)
        => Task.FromResult<DashboardHostObservation?>(null); // no independent host attestation store yet
}

internal sealed class DashboardRouteCatalog(ImmutableArray<DirectRoute> routes,SenderDestinations destinations,
    ImmutableDictionary<SourceIdentity,string> readerAliases)
{
    internal ImmutableArray<DirectRoute> Routes => routes;

    internal bool Owns(DashboardGrant grant)
    {
        var matches=routes.Where(r=>r.Source==grant.Source && r.RouteId==grant.RouteId).Take(2).ToArray();
        if (destinations.AccountAlias!=grant.Sender.AccountAlias || matches.Length!=1
            || (readerAliases.TryGetValue(grant.Source,out var alias)
                ? grant.EdgeReader?.AccountAlias!=alias : grant.EdgeReader is not null))
            return false;
        try
        {
            // Pure configuration validation: resolve the entire configured fanout
            // before exposing a route as an authorized dashboard catalog entry.
            var marker=new RelayPost(grant.Source,"dashboard-configuration-validation",DateTimeOffset.UnixEpoch,
                DateTimeOffset.UnixEpoch,"Configuration validation.",[]);
            _=destinations.Resolve(DispatchPostCommand.Create(grant.RouteId,"dashboard-config",marker,matches[0].Destinations));
            return true;
        }
        catch (Exception e) when (e is ArgumentException or InvalidOperationException) { return false; }
    }
    internal bool Admits(DispatchPostCommand command,DashboardGrant grant)
    {
        // Historical jobs may have a stale revision: expose status only for the
        // same configured source/route/ordered destination aliases/account.
        // Never silently show a job for a different route or sender.
        var route = routes.SingleOrDefault(r=>r.Source==grant.Source && r.RouteId==grant.RouteId);
        if (route == null || command.Post.Source != route.Source || command.RouteId != route.RouteId
            || !route.Destinations.SequenceEqual(command.Destinations) || destinations.AccountAlias != grant.Sender.AccountAlias)
            return false;
        try { _ = destinations.Resolve(command); return true; }
        catch (InvalidOperationException) { return false; }
    }
}

internal sealed class TableDashboardEvidenceReader(IAzureTableClientFactory factory,
    IPublicationIntentStore publications,IPublicationPayloadStore payloads,ITargetDeliveryStore targets,
    IRepository<FacebookPollProgress> checkpoints,DashboardRouteCatalog routes,IDashboardObservedStatusReader observed,TimeProvider clock,
    RecoveryScope owningScope,
    PreprocessRoutes? preprocessRoutes = null, IPreprocessInputStore? inputs = null, IRewriteResults? rewrites = null)
    : IDashboardEvidenceReader
{
    internal const int PageSize = 25;
    internal const int MaximumPages = 2;
    internal const int MaximumTargetReads = 64;

    public async Task<DashboardEvidence> ReadAsync(DashboardGrant grant,DashboardQuery query,int maximumJobs,CancellationToken token)
    {
        // The registration supplies exactly one owned recovery scope. A query or
        // constructed grant cannot move this reader to another storage authority.
        if (maximumJobs is < 1 or > OperatorDashboard.MaximumJobs || !ReferenceEquals(grant.Sender,owningScope)
            || owningScope.Environment is not ("TEST" or "PROD") || owningScope.Role!=RecoveryRole.Sender
            || owningScope.Operators.IsDefaultOrEmpty || owningScope.Operators.Length!=1
            || query.Environment != owningScope.Environment || query.SourceKey != Key(grant.Source)
            || query.RouteId != grant.RouteId || owningScope.SourceKeys.IsDefaultOrEmpty
            || !owningScope.SourceKeys.Contains(query.SourceKey,StringComparer.Ordinal) || !routes.Owns(grant))
            throw new InvalidOperationException("Dashboard evidence scope denied.");
        var actor=owningScope.Operators.Single();
        OperatorRecovery.Authorize(owningScope,actor);
        if (grant.EdgeReader is { } edgeReader)
        {
            if (grant.Source.Provider!=SourceKind.WhatsApp || edgeReader.Environment!=owningScope.Environment
                || edgeReader.Role!=RecoveryRole.Reader || edgeReader.SourceKeys.IsDefaultOrEmpty
                || !edgeReader.SourceKeys.Contains(query.SourceKey,StringComparer.Ordinal))
                throw new InvalidOperationException("Dashboard reader scope denied.");
            OperatorRecovery.Authorize(edgeReader,actor);
        }


        var sourceRead = await SourceAsync(grant,query,token);
        var jobsRead = await JobsAsync(grant,query,maximumJobs,token);
        var sender = await Optional(()=>observed.SessionAsync(grant.Sender,token),token);
        var reader = grant.Source.Provider == SourceKind.WhatsApp && grant.EdgeReader != null
            ? await Optional(()=>observed.SessionAsync(grant.EdgeReader,token),token) : null;
        var cloud = await Optional(()=>observed.HostAsync(query.Environment,HostRole.Dispatcher,grant.Sender.AccountAlias,token),token);
        var edge = await Optional(()=>observed.HostAsync(query.Environment,HostRole.Edge,query.SourceKey,token),token);
        return new(sourceRead.Observation,cloud,edge,sender,reader,jobsRead.Rows,jobsRead.Complete,sourceRead.Complete,jobsRead.Inputs);
    }

    private async Task<(RecoverySourceObservation? Observation,bool Complete)> SourceAsync(DashboardGrant grant,DashboardQuery query,CancellationToken token)
    {
        bool complete = false, verified = false;
        SourceObservation? latest = null;
        FacebookPollProgress? checkpoint = null;
        try
        {
            string filter = TableClient.CreateQueryFilter($"PartitionKey eq {query.SourceKey}");
            var scan = await ScanAsync(SourceObservation.Table,query.SourceKey,filter,
                ["PartitionKey","RowKey","ObservedAt","SkippedUnsupported"],PageSize*MaximumPages,token);
            complete = scan.Complete;
            SourceObservation? candidate = null;
            foreach (var row in scan.Rows)
            {
                var timestamp = row.GetDateTimeOffset("ObservedAt");
                var skipped = row.GetBoolean("SkippedUnsupported");
                if (timestamp == null || timestamp.Value.Offset != TimeSpan.Zero || timestamp > clock.GetUtcNow() || skipped == null)
                    throw new InvalidDataException("Invalid source observation.");
                if (candidate == null || timestamp > candidate.ObservedAt)
                    candidate = new() { Source=row.PartitionKey,Post=row.RowKey,ObservedAt=timestamp.Value,SkippedUnsupported=skipped.Value };
                // Equal timestamps may contain different skip outcomes; cannot
                // assert one uniquely latest event. Keep time but omit event.
                else if (timestamp == candidate.ObservedAt && candidate.SkippedUnsupported != skipped.Value)
                    complete = false;
            }
            if (complete) latest = candidate;
            verified = true;
        }
        catch (Exception) when (!token.IsCancellationRequested) { complete=false; latest=null; }
        if (grant.Source.Provider == SourceKind.FacebookPage)
        {
            try
            {
                checkpoint = await checkpoints.RetrieveAsync(query.SourceKey,"latest",cancellationToken:token);
                if (checkpoint != null && (checkpoint.Page != query.SourceKey || checkpoint.Checkpoint != "latest"
                    || checkpoint.CompletedAt.Offset != TimeSpan.Zero || checkpoint.CompletedAt > clock.GetUtcNow()))
                    throw new InvalidDataException("Invalid Page checkpoint.");
                verified = true;
            }
            catch (Exception) when (!token.IsCancellationRequested) { checkpoint=null; }
        }
        return (new(query.Environment,query.SourceKey,clock.GetUtcNow(),verified,latest,checkpoint),complete);
    }

    private async Task<(ImmutableArray<DashboardJobEvidence> Rows,bool Complete,ImmutableArray<DashboardPreprocessEvidence> Inputs)> JobsAsync(DashboardGrant grant,DashboardQuery query,
        int maximumJobs,CancellationToken token)
    {
        var found=ImmutableArray.CreateBuilder<DashboardJobEvidence>();
        bool complete;
        int remaining=MaximumTargetReads;
        IReadOnlyList<TableEntity> rows;
        try
        {
            string filter = query.JobId == null ? TableClient.CreateQueryFilter($"PartitionKey eq {query.SourceKey}")
                : TableClient.CreateQueryFilter($"PartitionKey eq {query.SourceKey} and JobId eq {query.JobId}");
            (rows,complete)=await ScanAsync(PublicationIntent.Table,query.SourceKey,filter,["PartitionKey","RowKey"],
                maximumJobs,token);
        }
        catch (Exception) when (!token.IsCancellationRequested) { return ([],false,[]); }

        bool preprocessSelected = preprocessRoutes?.IsSelectedRoute(query.RouteId) == true;
        foreach (var key in rows)
        {
            try
            {
                var stored = await publications.ReadAsync(query.SourceKey,key.RowKey,token);
                if (stored == null || stored.Intent.Source != query.SourceKey || stored.Intent.Post != key.RowKey
                    || (query.JobId != null && stored.Intent.JobId != query.JobId))
                { complete=false; continue; }
                var publication = stored.Intent;
                byte[] payload = await payloads.ReadAsync(publication.PayloadSha256,publication.PayloadLength,token);
                var command = PublicationIntentTransitions.Decode(publication,payload);
                if (command.RouteId != query.RouteId) continue; // historical unrelated route
                if (!routes.Admits(command,grant)) { complete=false; continue; }
                if (preprocessSelected)
                {
                    var input = await ReadPreprocessAsync(grant,query,key.RowKey,token);
                    if (input is null || rewrites == null || input.Input.Intent.JobId != publication.JobId)
                    { complete=false; continue; }
                    var original = PreprocessSourceOutbox.Decode(input.Input.Intent,input.Payload);
                    var rewrite = await rewrites.ReadAsync(publication.JobId,token);
                    if (rewrite == null) { complete=false; continue; }
                    VersionedRewrite.VerifyDispatch(rewrite,original,command);
                }
                FrozenDispatchPlan? plan = await targets.ReadPlanAsync(command.JobId,token);
                List<TargetDeliveryState> states = [];
                if (plan != null)
                {
                    _ = TargetDeliveryLedger.ValidatePayload(plan,payload);
                    if (plan.Targets.Any(t=>t.AccountAlias != grant.Sender.AccountAlias))
                    { complete=false; continue; }
                    if (plan.Targets.Length > remaining)
                    {
                        // Authoritative manifest, but target read budget exhausted.
                        // Empty rows project unavailable; do not claim a whole list.
                        complete=false;
                        found.Add(new(new(query.Environment,publication,plan,[],clock.GetUtcNow()),stored.ETag,payload));
                        break;
                    }
                    remaining -= plan.Targets.Length;
                    foreach (var target in plan.Targets)
                    {
                        try
                        {
                            var state=await targets.ReadAsync(command.JobId,target.TargetKey,token);
                            if (state != null)
                            {
                                TargetDeliveryLedger.ValidateState(state);
                                TargetDeliveryLedger.RequireSameSnapshot(state,target);
                                if (string.IsNullOrWhiteSpace(state.StoreETag)||state.StoreETag=="*") throw new InvalidDataException("Missing target ETag.");
                                states.Add(state);
                            }
                        }
                        catch (Exception) when (!token.IsCancellationRequested) { /* missing target remains unavailable */ }
                    }
                }
                found.Add(new(new(query.Environment,publication,plan,[..states],clock.GetUtcNow()),stored.ETag,payload));
            }
            catch (Exception) when (!token.IsCancellationRequested) { complete=false; /* no unverified job ID exposed */ }
        }
        ImmutableArray<DashboardPreprocessEvidence> pending = [];
        if (preprocessSelected)
        {
            var inputRead = await ListPreprocessAsync(grant,query,maximumJobs,found,token);
            pending=inputRead.Rows;
            complete &= inputRead.Complete;
        }
        return (found.ToImmutable(),complete,pending);
    }

    private async Task<DashboardPreprocessEvidence?> ReadPreprocessAsync(DashboardGrant grant,DashboardQuery query,string post,CancellationToken token)
    {
        var stored = inputs == null ? null : await inputs.ReadAsync(query.SourceKey,post,token);
        if (stored == null) return null;
        if (stored.Intent.Source != query.SourceKey || stored.Intent.Post != post ||
            (query.JobId != null && stored.Intent.JobId != query.JobId) || stored.Intent.CapturedAt > clock.GetUtcNow())
            throw new InvalidDataException("Preprocess input scope differs.");
        byte[] bytes=await payloads.ReadAsync(stored.Intent.PayloadSha256,stored.Intent.PayloadLength,token);
        var command=PreprocessSourceOutbox.Decode(stored.Intent,bytes);
        if (command.Original.RouteId != query.RouteId || !routes.Admits(command.Original,grant)
            || preprocessRoutes?.Admits(command) != true)
            return null;
        return new(stored,bytes,clock.GetUtcNow());
    }

    private async Task<(ImmutableArray<DashboardPreprocessEvidence> Rows,bool Complete)> ListPreprocessAsync(
        DashboardGrant grant,DashboardQuery query,int maximumJobs,ImmutableArray<DashboardJobEvidence>.Builder dispatch,CancellationToken token)
    {
        if(inputs == null || rewrites == null) return ([],false);
        IReadOnlyList<TableEntity> rows;
        bool complete;
        try
        {
            string filter=query.JobId == null ? TableClient.CreateQueryFilter($"PartitionKey eq {query.SourceKey}")
                : TableClient.CreateQueryFilter($"PartitionKey eq {query.SourceKey} and JobId eq {query.JobId}");
            (rows,complete)=await ScanAsync(PreprocessInputRecord.Table,query.SourceKey,filter,
                ["PartitionKey","RowKey","JobId"],maximumJobs,token);
        }
        catch(Exception) when(!token.IsCancellationRequested) { return ([],false); }
        var found=ImmutableArray.CreateBuilder<DashboardPreprocessEvidence>();
        foreach(var key in rows)
        {
            try
            {
                var input=await ReadPreprocessAsync(grant,query,key.RowKey,token);
                if(input == null || key.GetString("JobId") != input.Input.Intent.JobId)
                { complete=false; continue; }
                var intent=input.Input.Intent;
                // A verified dispatch already took precedence. Do not report a
                // second stage row, even when its input is still in-flight.
                if(dispatch.Any(j=>j.Job.Publication?.Post==intent.Post && j.Job.Publication.JobId==intent.JobId))
                    continue;
                // If the downstream scan was truncated/raced/conflicted, do
                // not report an input as pending despite surviving dispatch.
                if(await publications.ReadAsync(query.SourceKey,intent.Post,token) != null)
                { complete=false; continue; }
                if(query.TargetKey != null) { complete=false; continue; }
                if(dispatch.Count+found.Count>=maximumJobs) { complete=false; break; }
                found.Add(input);
            }
            catch(Exception) when(!token.IsCancellationRequested){complete=false;}
        }
        return(found.ToImmutable(),complete);
    }

    private async Task<(IReadOnlyList<TableEntity> Rows,bool Complete)> ScanAsync(string tableName,string partition,string filter,
        string[] select,int maximumRows,CancellationToken token)
    {
        var service=await factory.CreateClientAsync([DatabasePermissions.Query],tableName,partition,token);
        var table=service.GetTableClient(tableName);
        int pageSize=Math.Min(PageSize,maximumRows);
        await using var pages=table.QueryAsync<TableEntity>(filter,maxPerPage:pageSize,select:select,cancellationToken:token)
            .AsPages(pageSizeHint:pageSize).GetAsyncEnumerator(token);
        List<TableEntity> rows=[];
        HashSet<string> seen=new(StringComparer.Ordinal);
        for (int i=0;i<MaximumPages;i++)
        {
            if (!await pages.MoveNextAsync()) return (rows,true);
            var page=pages.Current;
            if (page.Values.Count>pageSize || page.Values.Any(r=>r.PartitionKey!=partition || !Digest(r.RowKey)||!seen.Add(r.RowKey)))
                throw new InvalidDataException("Dashboard Table page exceeded scoped bounds.");
            if (rows.Count+page.Values.Count>maximumRows) return (rows,false);
            rows.AddRange(page.Values);
            if (string.IsNullOrEmpty(page.ContinuationToken)) return (rows,true);
            if (rows.Count>=maximumRows) return (rows,false);
        }
        return (rows,false);
    }

    private static async Task<T?> Optional<T>(Func<Task<T?>> read,CancellationToken token) where T:class
    {
        try { return await read(); }
        catch (Exception) when (!token.IsCancellationRequested) { return null; }
    }
    private static string Key(SourceIdentity source)=>$"{(int)source.Provider}-{source.SourceId}";
    private static bool Digest(string value)=>value is {Length:64}&&value.All(char.IsAsciiHexDigitLower);
}
