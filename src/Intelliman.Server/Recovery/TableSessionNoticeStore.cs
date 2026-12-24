using System.Net;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Azure;
using Azure.Data.Tables;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Recovery;
using Niobium;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Recovery;

// The role-local monitor and deterministic incident intents occupy the same
// partition so a monitor transition and every new notice are atomic.
internal sealed class TableSessionNoticeStore(IAzureTableClientFactory factory) : ISessionNoticeStore
{
    internal const string Table = "SessionRecoveryNotices";
    private const string Monitor = "monitor";
    private const string Cursor = "due-cursor";
    private static readonly JsonSerializerOptions Json = new(JsonSerializerOptions.Web)
    {
        AllowDuplicateProperties = false, UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow
    };

    internal static string Partition(string environment, RecoveryRole role, string account)
    {
        if (environment is not ("TEST" or "PROD") || !Enum.IsDefined(role))
            throw new InvalidOperationException("Session notification scope differs.");
        return $"{environment}-{role.ToString().ToLowerInvariant()}-{SourceIdentity.RequireAlias(account)}";
    }
    private static string Partition(RecoveryScope scope) => Partition(scope.Environment, scope.Role, scope.AccountAlias);
    private static string Partition(SessionMonitor monitor) => Partition(monitor.Environment, monitor.Role, monitor.AccountAlias);
    private static string Partition(SessionNotice notice) => Partition(notice.Environment, notice.Role, notice.AccountAlias);
    private static string NoticeRow(string id) => id is { Length: 64 } && id.All(char.IsAsciiHexDigitLower)
        ? "notice-" + id : throw new InvalidDataException("Invalid session notice identity.");
    private static ETag Tag(string? value) => !string.IsNullOrWhiteSpace(value) && value.Trim() == value && value != "*" && value.Length <= 512
        ? new(value) : throw new InvalidDataException("Expected a provider ETag.");
    private static string Encode<T>(T value)
    {
        string json = JsonSerializer.Serialize(value, Json);
        if (Encoding.Unicode.GetByteCount(json) > 60 * 1024)
            throw new InvalidDataException("Notice record too large.");
        return json;
    }
    private static T Decode<T>(TableEntity entity)
    {
        string json = entity.GetString("StateJson") ?? throw new InvalidDataException("Missing notice state.");
        if (Encoding.Unicode.GetByteCount(json) > 60 * 1024)
            throw new InvalidDataException("Notice record too large.");
        return JsonSerializer.Deserialize<T>(json, Json) ?? throw new InvalidDataException("Missing notice state.");
    }
    private async Task<TableClient> ClientAsync(string partition, DatabasePermissions[] permissions, CancellationToken token)
        => (await factory.CreateClientAsync(permissions, Table, partition, token)).GetTableClient(Table);

    private static TableEntity Row(string partition, SessionMonitor monitor)
        => new(partition, Monitor) { ["SchemaVersion"] = 1, ["StateJson"] = Encode(monitor with { StoreETag = null }) };

    private static TableEntity Row(string partition, SessionNotice notice)
    {
        bool active = notice.State is SessionNoticeState.Ready or SessionNoticeState.Claimed;
        return new TableEntity(partition, NoticeRow(notice.NoticeId))
        {
            ["SchemaVersion"] = 1, ["StateJson"] = Encode(notice with { StoreETag = null }),
            ["RecoveryActive"] = active,
            ["DueUtc"] = notice.State == SessionNoticeState.Claimed
                ? notice.ClaimExpiresAt ?? throw new InvalidDataException("Missing notice claim deadline.") : notice.NextAttemptAt
        };
    }
    private static async Task<TableEntity?> ReadAsync(TableClient client, string partition, string row, CancellationToken token)
    {
        var result = await client.GetEntityIfExistsAsync<TableEntity>(partition, row, cancellationToken: token);
        if (!result.HasValue) return null;
        var value = result.Value!;
        if (value.PartitionKey != partition || value.RowKey != row || value.GetInt32("SchemaVersion") != 1)
            throw new InvalidDataException("Session notification record scope differs.");
        _ = Tag(value.ETag.ToString());
        return value;
    }
    internal async Task EnsureMonitorAsync(RecoveryScope scope, CancellationToken token)
    {
        if (await ReadMonitorAsync(scope, token) != null) return;
        string partition = Partition(scope);
        var table = await ClientAsync(partition, [DatabasePermissions.Add], token);
        SessionMonitor initial = new(scope.Environment, scope.Role, scope.AccountAlias, 0, 0, false,
            RecoveryObservedSession.Unavailable, null);
        try { await table.AddEntityAsync(Row(partition, initial), token); }
        catch (RequestFailedException e) when (e.Status == 409) { /* other monitor exists */ }
    }
    public async Task<SessionMonitor?> ReadMonitorAsync(RecoveryScope scope, CancellationToken token)
    {
        string partition = Partition(scope);
        var table = await ClientAsync(partition, [DatabasePermissions.Query], token);
        var value = await ReadAsync(table, partition, Monitor, token);
        if (value == null) return null;
        SessionMonitor state = Decode<SessionMonitor>(value);
        if (Partition(state) != partition || state.StoreETag != null || state.Version < 0 || state.IncidentSequence < 0
            || !Enum.IsDefined(state.LastObservedState))
            throw new InvalidDataException("Invalid session monitor.");
        return state with { StoreETag = value.ETag.ToString() };
    }
    public async Task<SessionNotice?> ReadNoticeAsync(RecoveryScope scope, string noticeId, CancellationToken token)
    {
        string partition = Partition(scope);
        var table = await ClientAsync(partition, [DatabasePermissions.Query], token);
        var value = await ReadAsync(table, partition, NoticeRow(noticeId), token);
        if (value == null) return null;
        SessionNotice notice = Decode<SessionNotice>(value);
        var projected = Row(partition, notice);
        if (Partition(notice) != partition || notice.NoticeId != noticeId || notice.StoreETag != null || notice.Version < 0
            || notice.Attempts < 0 || !Enum.IsDefined(notice.State) || !Enum.IsDefined(notice.Kind)
            || value.GetBoolean("RecoveryActive") != projected.GetBoolean("RecoveryActive")
            || value.GetDateTimeOffset("DueUtc") != projected.GetDateTimeOffset("DueUtc"))
            throw new InvalidDataException("Invalid session notice state.");
        return notice with { StoreETag = value.ETag.ToString() };
    }
    internal sealed record DueCursor(long Version,string? Continuation,DateTimeOffset? Cutoff,string? StoreETag = null);
    internal sealed record DuePage(DueCursor? Previous,DateTimeOffset Cutoff,string? Continuation,IReadOnlyList<string> NoticeIds);

    internal async Task<DuePage> ReadDueAsync(RecoveryScope scope, DateTimeOffset now, int limit, CancellationToken token)
    {
        if (now.Offset != TimeSpan.Zero || limit is < 1 or > 50) throw new ArgumentOutOfRangeException(nameof(limit));
        string partition = Partition(scope);
        var table = await ClientAsync(partition, [DatabasePermissions.Query], token);
        var saved = await ReadAsync(table,partition,Cursor,token);
        DueCursor? cursor = saved is null ? null : Decode<DueCursor>(saved);
        if (cursor != null)
        {
            if (cursor.Version < 1 || cursor.StoreETag != null || (cursor.Continuation is null) != (cursor.Cutoff is null)
                || cursor.Cutoff is { } old && old.Offset != TimeSpan.Zero)
                throw new InvalidDataException("Invalid session notification scan cursor.");
            Intelliman.Core.Direct.PublicationRecovery.ValidateContinuation(cursor.Continuation);
            cursor = cursor with { StoreETag = saved!.ETag.ToString() };
        }
        DateTimeOffset cutoff = cursor?.Cutoff ?? now;
        string filter = TableClient.CreateQueryFilter($"PartitionKey eq {partition} and RecoveryActive eq {true} and DueUtc le {cutoff}");
        await using var pages = table.QueryAsync<TableEntity>(filter, maxPerPage: limit,
            select: ["PartitionKey", "RowKey"], cancellationToken: token).AsPages(cursor?.Continuation,limit).GetAsyncEnumerator(token);
        if (!await pages.MoveNextAsync()) return new(cursor,cutoff,null,[]);
        var page = pages.Current;
        Intelliman.Core.Direct.PublicationRecovery.ValidateContinuation(page.ContinuationToken);
        if (page.ContinuationToken != null && page.ContinuationToken == cursor?.Continuation)
            throw new InvalidDataException("Notification scan did not progress.");
        var found = page.Values;
        if (found.Count > limit || found.Any(r => r.PartitionKey != partition || !r.RowKey.StartsWith("notice-", StringComparison.Ordinal)))
            throw new InvalidDataException("Session notification query exceeded its scope.");
        return new(cursor,cutoff,page.ContinuationToken,found.Select(r => { string id = r.RowKey[7..]; _ = NoticeRow(id); return id; }).ToArray());
    }
    internal async Task<bool> AdvanceDueAsync(RecoveryScope scope, DuePage page, CancellationToken token)
    {
        string partition = Partition(scope);
        Intelliman.Core.Direct.PublicationRecovery.ValidateContinuation(page.Continuation);
        if (page.Cutoff.Offset != TimeSpan.Zero || page.Previous?.Cutoff is {} prior && prior != page.Cutoff)
            throw new InvalidDataException("Session notice cursor scope changed.");
        if (page.Previous?.Continuation == null && page.Continuation == null)
            return true; // no cursor change needed after complete first page
        var next = new DueCursor(checked((page.Previous?.Version ?? 0)+1),page.Continuation,
            page.Continuation is null ? null : page.Cutoff);
        TableEntity value = new(partition,Cursor) { ["SchemaVersion"] = 1, ["StateJson"] = Encode(next) };
        var table = await ClientAsync(partition,[page.Previous is null ? DatabasePermissions.Add : DatabasePermissions.Update],token);
        try
        {
            if (page.Previous == null) await table.AddEntityAsync(value,token);
            else await table.UpdateEntityAsync(value,Tag(page.Previous.StoreETag),TableUpdateMode.Replace,token);
            return true;
        }
        catch (RequestFailedException e) when (e.Status is 409 or 412) { return false; }
    }
    public async Task<bool> TryObserveAsync(SessionMonitor expected, SessionMonitor replacement, IReadOnlyList<SessionNotice> intents,
        CancellationToken token)
    {
        string partition = Partition(expected);
        if (Partition(replacement) != partition || replacement.Version != checked(expected.Version + 1)
            || replacement.StoreETag != expected.StoreETag || intents.Count > 2
            || intents.Select(x => x.NoticeId).Distinct().Count() != intents.Count
            || intents.Any(n => Partition(n) != partition || n.Version != 0 || n.Attempts != 0
                || n.StoreETag != null || n.State != SessionNoticeState.Ready))
            throw new InvalidOperationException("Invalid monitor/notice transition.");
        var table = await ClientAsync(partition, [DatabasePermissions.Update, DatabasePermissions.Add], token);
        List<TableTransactionAction> actions = [new(TableTransactionActionType.UpdateReplace, Row(partition, replacement), Tag(expected.StoreETag))];
        actions.AddRange(intents.Select(n => new TableTransactionAction(TableTransactionActionType.Add, Row(partition, n))));
        try { await table.SubmitTransactionAsync(actions, token); return true; }
        catch (RequestFailedException e) when (e.Status is 409 or 412) { return false; }
    }
    public async Task<bool> TryReplaceNoticeAsync(SessionNotice expected, SessionNotice replacement, CancellationToken token)
    {
        string partition = Partition(expected);
        if (Partition(replacement) != partition || replacement.NoticeId != expected.NoticeId || replacement.Version != checked(expected.Version + 1)
            || replacement.Kind != expected.Kind || replacement.IncidentSequence != expected.IncidentSequence
            || replacement.CreatedAt != expected.CreatedAt || replacement.ExpiresAt != expected.ExpiresAt
            || replacement.PolicyDueAt != expected.PolicyDueAt || replacement.ObservedAt != expected.ObservedAt
            || replacement.ObservedState != expected.ObservedState || replacement.StoreETag != expected.StoreETag)
            throw new InvalidOperationException("Invalid notification transition.");
        var table = await ClientAsync(partition, [DatabasePermissions.Update], token);
        try
        {
            await table.UpdateEntityAsync(Row(partition, replacement), Tag(expected.StoreETag), TableUpdateMode.Replace, token);
            return true;
        }
        catch (RequestFailedException e) when (e.Status is 409 or 412) { return false; }
    }
}
