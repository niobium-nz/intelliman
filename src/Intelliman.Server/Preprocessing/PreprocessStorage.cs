using System.Net;
using System.Security.Cryptography;
using System.Text.Json;
using Azure;
using Azure.Data.Tables;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Direct;
using Intelliman.Core.Preprocessing;
using Niobium;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Preprocessing;

// Reuse the existing Niobium repository. The public SDK is needed only for
// bounded paged recovery, as with the existing dispatch outbox.
internal static class PreprocessConflicts
{
    internal static bool IsCreate(Exception error) => error is RequestFailedException
        { Status: 409, ErrorCode: "EntityAlreadyExists" } || error is HttpRequestException
        { StatusCode: HttpStatusCode.Conflict, InnerException: RequestFailedException { ErrorCode: "EntityAlreadyExists" } };
    internal static bool IsReplace(Exception error) => error is RequestFailedException { Status: 412 }
        || error is HttpRequestException {StatusCode: HttpStatusCode.PreconditionFailed};
}

internal sealed class TablePreprocessInputStore(IRepository<PreprocessInputRecord> repository) : IPreprocessInputStore
{
    private static PreprocessInputRecord Encode(PublicationIntent intent, string? etag = null)
    {
        PublicationIntentTransitions.Validate(intent);
        if (intent.ETag is not null) throw new InvalidDataException("Unexpected input transition ETag.");
        return new() { Source = intent.Source, Post = intent.Post, JobId = intent.JobId, State = intent.State, ETag = etag,
            IntentJson = JsonSerializer.Serialize(intent, JsonSerializerOptions.Web) };
    }

    public async Task<StoredPublicationIntent?> ReadAsync(string source, string post, CancellationToken token)
    {
        var row = await repository.RetrieveAsync(source, post, cancellationToken: token);
        if (row is null) return null;
        if (row.SchemaVersion != 1 || row.Source != source || row.Post != post ||
            row.IntentJson is not { Length: > 0 and <= 8192 })
            throw new InvalidDataException("Invalid preprocess input row.");
        var input = JsonSerializer.Deserialize<PublicationIntent>(row.IntentJson, JsonSerializerOptions.Web)
            ?? throw new InvalidDataException("Missing preprocess input state.");
        PublicationIntentTransitions.Validate(input);
        if (input.ETag is not null || input.Source != source || input.Post != post || input.JobId != row.JobId || input.State != row.State)
            throw new InvalidDataException("Preprocess input row differs from normalized state.");
        return new(input, row.ETag ?? "");
    }

    public async Task<bool> TryCreateAsync(PublicationIntent intent, CancellationToken token)
    {
        if (intent.State != PublicationIntent.Ready || intent.Version != 1 || intent.Attempts != 0)
            throw new InvalidOperationException("Expected first preprocess input.");
        try { _ = await repository.CreateAsync([Encode(intent)], replaceIfExist:false, cancellationToken:token); return true; }
        catch (Exception error) when (PreprocessConflicts.IsCreate(error)) { return false; }
    }

    public async Task<bool> TryReplaceAsync(string expectedETag, PublicationIntent replacement, CancellationToken token)
    {
        _ = new StoredPublicationIntent(replacement, expectedETag);
        if (replacement.Version < 2) throw new InvalidOperationException("Expected conditional input successor.");
        try { _ = await repository.UpdateAsync([Encode(replacement, expectedETag)],
            preconditionCheck:true, mergeIfExists:false, cancellationToken:token); return true; }
        catch (Exception error) when (PreprocessConflicts.IsReplace(error)) { return false; }
    }
}

// Small immutable metadata in Table, complete typed rewritten content in the
// existing private content-addressed Blob service. A racing writer never
// overwrites an already committed result or reports an unverified write.
internal sealed class TableRewriteResults(IRepository<RewriteResultRecord> repository,
    IPublicationPayloadStore blobs) : IRewriteResults
{
    private static void Validate(RewriteResultRecord row, string job)
    {
        if (row.SchemaVersion != 1 || row.Scope != RewriteResultRecord.Partition || row.JobId != job
            || job is not { Length:64 } || !job.All(char.IsAsciiHexDigitLower)
            || row.PayloadSha256 is not { Length:64 } || !row.PayloadSha256.All(char.IsAsciiHexDigitLower)
            || row.PayloadLength is <1 or > PublicationIntentTransitions.MaximumPayloadBytes)
            throw new InvalidDataException("Invalid saved rewrite metadata.");
    }

    public async Task<SavedRewrite?> ReadAsync(string jobId, CancellationToken token)
    {
        var row = await repository.RetrieveAsync(RewriteResultRecord.Partition, jobId, cancellationToken:token);
        if (row is null) return null;
        Validate(row,jobId);
        var bytes = await blobs.ReadAsync(row.PayloadSha256, row.PayloadLength, token);
        if (bytes.Length != row.PayloadLength || Convert.ToHexStringLower(SHA256.HashData(bytes)) != row.PayloadSha256)
            throw new InvalidDataException("Saved rewrite bytes differ.");
        var saved = JsonSerializer.Deserialize<SavedRewrite>(bytes, JsonSerializerOptions.Web)
            ?? throw new InvalidDataException("Saved rewrite missing.");
        if (saved.Dispatch?.JobId != jobId) throw new InvalidDataException("Saved rewrite job differs.");
        return saved;
    }

    public async Task<bool> TryCreateAsync(string jobId, SavedRewrite result, CancellationToken token)
    {
        if (result.Dispatch.JobId != jobId) throw new InvalidDataException("Unexpected saved rewrite job.");
        byte[] bytes = JsonSerializer.SerializeToUtf8Bytes(result, JsonSerializerOptions.Web);
        var row = new RewriteResultRecord{JobId=jobId, PayloadSha256=Convert.ToHexStringLower(SHA256.HashData(bytes)),
            PayloadLength=bytes.Length};
        Validate(row,jobId);
        await blobs.PutAsync(row.PayloadSha256, bytes, token);
        try { _ = await repository.CreateAsync([row],replaceIfExist:false,cancellationToken:token);return true; }
        catch(Exception error) when (PreprocessConflicts.IsCreate(error)) { return false; }
    }
}

internal sealed class TablePreprocessScan(IAzureTableClientFactory factory, IRepository<PreprocessInputCursor> repository)
{
    public async Task<PreprocessInputCursor?> ReadCursorAsync(CancellationToken token)
    {
        var row = await repository.RetrieveAsync(PreprocessInputCursor.Partition, PreprocessInputCursor.Row,
            cancellationToken:token);
        if (row is not null)
        {
            if (row.SchemaVersion != 1 || row.Scope != PreprocessInputCursor.Partition || row.Cursor != PreprocessInputCursor.Row
                || row.Version < 1 || string.IsNullOrWhiteSpace(row.ETag) || row.ETag=="*")
                throw new InvalidDataException("Invalid preprocess recovery checkpoint.");
            PublicationRecovery.ValidateContinuation(row.Continuation);
        }
        return row;
    }

    public async Task<PublicationScanPage> ReadPageAsync(string? continuation, int limit, CancellationToken token)
    {
        PublicationRecovery.ValidateContinuation(continuation);
        if (limit is <1 or >100) throw new ArgumentOutOfRangeException(nameof(limit));
        var service = await factory.CreateClientAsync([DatabasePermissions.Query], PreprocessInputRecord.Table,
            cancellationToken:token);
        TableClient table = service.GetTableClient(PreprocessInputRecord.Table);
        var filter = TableClient.CreateQueryFilter($"State eq {PublicationIntent.Ready} or State eq {PublicationIntent.Publishing}");
        await using var pages = table.QueryAsync<TableEntity>(filter,maxPerPage:limit,
            select:["PartitionKey","RowKey"],cancellationToken:token).AsPages(continuation,limit).GetAsyncEnumerator(token);
        if (!await pages.MoveNextAsync()) return new([],null);
        var page = pages.Current;
        PublicationRecovery.ValidateContinuation(page.ContinuationToken);
        if (page.Values.Count>limit || page.ContinuationToken is not null && page.ContinuationToken==continuation)
            throw new InvalidDataException("Preprocess scan did not advance.");
        return new(page.Values.Select(row=>new PublicationKey(row.PartitionKey,row.RowKey)).ToArray(),page.ContinuationToken);
    }

    public async Task<bool> AdvanceAsync(PreprocessInputCursor? previous, string? next, CancellationToken token)
    {
        PublicationRecovery.ValidateContinuation(next);
        var cursor = new PreprocessInputCursor{Version=checked((previous?.Version??0)+1),ETag=previous?.ETag,Continuation=next};
        try
        {
            if(previous is null) _=await repository.CreateAsync([cursor],replaceIfExist:false,cancellationToken:token);
            else _=await repository.UpdateAsync([cursor],preconditionCheck:true,mergeIfExists:false,cancellationToken:token);
            return true;
        }
        catch(Exception error) when(PreprocessConflicts.IsCreate(error)||PreprocessConflicts.IsReplace(error)){return false;}
    }
}
