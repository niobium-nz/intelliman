using System.Collections.Immutable;
using System.Net;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Azure;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Niobium;

namespace Intelliman.Server.Direct;

// Point operations only. No queue transaction, no auto-retry or upsert on uncertain writes.
// The manifest is immutable and compact: one shared operation list, one descriptor per target.
internal sealed class TableTargetDeliveryStore(IRepository<DispatchTargetManifest> manifests,
    IRepository<TargetDeliveryRecord> targets) : ITargetDeliveryStore
{
    private const int MaximumPropertyBytes = 60 * 1024; // Table strings are UTF-16; below 64 KiB.
    private static readonly JsonSerializerOptions Json = new(JsonSerializerOptions.Web)
    {
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
        AllowDuplicateProperties = false
    };

    private sealed record TargetDescriptor(string TargetKey, string SnapshotSha256, string AccountAlias,
        string GroupAlias, string BindingSha256);

    private sealed record CompactPlan(string JobId, string PlanSha256, string PayloadSha256, int PayloadLength,
        ImmutableArray<TargetOperation> Operations, ImmutableArray<TargetDescriptor> Targets);

    private static string Encode<T>(T value)
    {
        string json = JsonSerializer.Serialize(value, Json);
        if (Encoding.Unicode.GetByteCount(json) > MaximumPropertyBytes)
            throw new InvalidDataException("Target delivery Table property exceeds its bound.");
        return json;
    }

    private static T Decode<T>(string json)
    {
        if (json == null || Encoding.Unicode.GetByteCount(json) > MaximumPropertyBytes)
            throw new InvalidDataException("Target delivery Table property exceeds its bound.");
        return JsonSerializer.Deserialize<T>(json, Json) ?? throw new InvalidDataException("Missing target delivery data.");
    }

    private static void Digest(string value)
    {
        if (value is not { Length: 64 } || !value.All(char.IsAsciiHexDigitLower))
            throw new InvalidDataException("Invalid target delivery key.");
    }

    private static string Tag(string? value)
    {
        if (string.IsNullOrWhiteSpace(value) || value == "*" || value.Trim() != value || value.Length > 256)
            throw new InvalidDataException("Target delivery row requires a provider ETag.");
        return value;
    }

    public async Task<FrozenDispatchPlan?> ReadPlanAsync(string jobId, CancellationToken token)
    {
        Digest(jobId);
        DispatchTargetManifest? row = await manifests.RetrieveAsync(jobId, DispatchTargetManifest.Row, cancellationToken: token);
        if (row == null)
            return null;
        _ = Tag(row.ETag);
        CompactPlan data = Decode<CompactPlan>(row.PlanJson);
        if (row.SchemaVersion != TargetDeliveryRecord.CurrentSchema || row.JobId != jobId
            || row.RowKey != DispatchTargetManifest.Row || data.JobId != jobId || data.PlanSha256 != row.PlanSha256
            || data.Targets.IsDefaultOrEmpty || data.Targets.Length > TargetDeliveryLedger.MaximumTargets)
            throw new InvalidDataException("Invalid target manifest row.");
        FrozenDispatchPlan plan = new(jobId, data.PlanSha256, [.. data.Targets.Select(t =>
            new FrozenTarget(jobId, t.TargetKey, t.SnapshotSha256, t.AccountAlias, t.GroupAlias, t.BindingSha256, data.Operations))],
            data.PayloadSha256, data.PayloadLength);
        TargetDeliveryLedger.ValidatePlan(plan);
        return plan;
    }

    public async Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan, CancellationToken token)
    {
        TargetDeliveryLedger.ValidatePlan(plan);
        CompactPlan compact = new(plan.JobId, plan.PlanSha256, plan.PayloadSha256, plan.PayloadLength, plan.Targets[0].Operations,
            [.. plan.Targets.Select(t => new TargetDescriptor(t.TargetKey, t.SnapshotSha256, t.AccountAlias, t.GroupAlias, t.BindingSha256))]);
        DispatchTargetManifest row = new() { JobId = plan.JobId, SchemaVersion = TargetDeliveryRecord.CurrentSchema,
            PlanSha256 = plan.PlanSha256, PlanJson = Encode(compact) };
        return await CreateAsync(manifests, row, token);
    }

    public async Task<TargetDeliveryState?> ReadAsync(string jobId, string targetKey, CancellationToken token)
    {
        Digest(jobId);
        Digest(targetKey);
        TargetDeliveryRecord? row = await targets.RetrieveAsync(jobId, targetKey, cancellationToken: token);
        if (row == null)
            return null;
        TargetDeliveryState state = Decode<TargetDeliveryState>(row.StateJson);
        if (row.SchemaVersion != TargetDeliveryRecord.CurrentSchema || row.JobId != jobId || row.TargetKey != targetKey
            || state.Target.JobId != jobId || state.Target.TargetKey != targetKey || state.Target.SnapshotSha256 != row.SnapshotSha256
            || state.StoreETag != null)
            throw new InvalidDataException("Invalid target delivery row.");
        TargetDeliveryLedger.ValidateState(state);
        TargetRecoveryIndex expected = TargetRecoveryIndex.From(state);
        // Legacy rows without an index remain readable, but require explicit backfill before scan rollout.
        if ((row.RecoveryEligible.HasValue || row.RecoveryNotBefore.HasValue || row.RecoveryUntil.HasValue)
            && (row.RecoveryEligible != expected.Eligible || row.RecoveryNotBefore != expected.NotBefore
                || row.RecoveryUntil != expected.Until))
            throw new InvalidDataException("Target recovery projection differs from validated state.");
        await RequireManifestAsync(state, token);
        return state with { StoreETag = Tag(row.ETag) };
    }

    public async Task<bool> TryCreateAsync(TargetDeliveryState initial, CancellationToken token)
    {
        TargetDeliveryLedger.ValidateState(initial);
        if (initial.Version != 0 || initial.StoreETag != null || initial.LastHistory != null)
            throw new InvalidOperationException("Expected a new target.");
        await RequireManifestAsync(initial, token);
        return await CreateAsync(targets, Row(initial, null), token);
    }

    public async Task<bool> TryReplaceAsync(TargetDeliveryState expected, TargetDeliveryState replacement, CancellationToken token)
    {
        TargetDeliveryLedger.ValidateState(expected);
        TargetDeliveryLedger.ValidateState(replacement);
        string tag = Tag(expected.StoreETag);
        _ = TargetDeliveryLedger.RequireTransition(expected, replacement);
        TargetDeliveryState? current = await ReadAsync(expected.Target.JobId, expected.Target.TargetKey, token);
        if (current == null || current.StoreETag != tag || Encode(current) != Encode(expected))
            return false;
        // ETag still guards races between the point read and replacement.
        try
        {
            _ = await targets.UpdateAsync([Row(replacement, tag)], preconditionCheck: true, mergeIfExists: false, cancellationToken: token);
            return true;
        }
        catch (RequestFailedException error) when (error.Status == 412) { return false; }
        catch (HttpRequestException error) when (error.StatusCode == HttpStatusCode.PreconditionFailed) { return false; }
    }

    private async Task RequireManifestAsync(TargetDeliveryState state, CancellationToken token)
    {
        FrozenDispatchPlan? plan = await ReadPlanAsync(state.Target.JobId, token);
        FrozenTarget? target = plan?.Targets.SingleOrDefault(t => t.TargetKey == state.Target.TargetKey);
        if (target == null)
            throw new InvalidDataException("Missing frozen target manifest.");
        TargetDeliveryLedger.RequireSameSnapshot(state, target);
    }

    private static TargetDeliveryRecord Row(TargetDeliveryState state, string? tag)
    {
        TargetRecoveryIndex index = TargetRecoveryIndex.From(state);
        return new()
        {
            JobId = state.Target.JobId, TargetKey = state.Target.TargetKey, ETag = tag,
            SchemaVersion = TargetDeliveryRecord.CurrentSchema, SnapshotSha256 = state.Target.SnapshotSha256,
            StateJson = Encode(state with { StoreETag = null }),
            RecoveryEligible = index.Eligible, RecoveryNotBefore = index.NotBefore, RecoveryUntil = index.Until
        };
    }

    private static async Task<bool> CreateAsync<T>(IRepository<T> repository, T row, CancellationToken token) where T : class
    {
        try
        {
            _ = await repository.CreateAsync([row], replaceIfExist: false, cancellationToken: token);
            return true;
        }
        catch (RequestFailedException e) when (e.Status == 409 && e.ErrorCode == "EntityAlreadyExists") { return false; }
        catch (HttpRequestException e) when (e.StatusCode == HttpStatusCode.Conflict
            && e.InnerException is RequestFailedException { ErrorCode: "EntityAlreadyExists" }) { return false; }
    }
}
