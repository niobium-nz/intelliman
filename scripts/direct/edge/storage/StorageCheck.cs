// IM-111 (#17). Synthetic TEST evidence, outside the relay's observation and media keys.
using System.Security.Cryptography;
using Azure;
using Azure.Data.Tables;
using Azure.Storage.Blobs;
using Azure.Storage.Blobs.Models;
using Intelliman.Contracts.Direct;

namespace Intelliman.EdgeStorageCheck;

internal sealed class StorageCheck(TableServiceClient tables, BlobContainerClient media, Guid id)
{
    private const string Row = "probe";
    private readonly string key = "TEST_EDGE_" + id.ToString("N");
    private static readonly string[] Targets = [SourceObservation.Table, FacebookPollProgress.Table];

    public string Stage { get; private set; } = "setup";

    public async Task RunAsync(bool inspect, TextWriter output, CancellationToken token)
    {
        foreach (string table in Targets)
        {
            TableClient client = tables.GetTableClient(table);
            Stage = table + " lookup";
            bool exists = await HasRowAsync(client, key, Row, token);
            if (inspect)
            {
                output.WriteLine($"{table} {(exists ? "present" : "absent")}");
                continue;
            }

            Require(!exists);
            string marker = Guid.NewGuid().ToString("N");
            Stage = table + " insert";
            Response added = await client.AddEntityAsync(new TableEntity(key, Row) { ["Marker"] = marker }, token);
            ETag tag = Exact(added.Headers.ETag);
            Stage = table + " readback";
            TableEntity read = (await client.GetEntityAsync<TableEntity>(key, Row, cancellationToken: token)).Value;
            Require(read.ETag == tag && read.GetString("Marker") == marker);
            Stage = table + " cleanup";
            Response removed = await client.DeleteEntityAsync(key, Row, tag, token);
            Require(removed.Status == 204 && !await HasRowAsync(client, key, Row, token));
            output.WriteLine(table + " verified");
        }

        BlobClient blob = media.GetBlobClient(key + "/probe");
        Stage = "media lookup";
        bool present = await HasBlobAsync(blob, token);
        if (inspect)
        {
            output.WriteLine($"media {(present ? "present" : "absent")}");
            return;
        }

        Require(!present);
        byte[] bytes = RandomNumberGenerator.GetBytes(32);
        Stage = "media upload";
        BlobUploadOptions options = new() { Conditions = new() { IfNoneMatch = ETag.All } };
        BlobContentInfo saved = (await blob.UploadAsync(BinaryData.FromBytes(bytes), options, token)).Value;
        ETag version = Exact(saved.ETag);
        Stage = "media readback";
        BlobRequestConditions match = new() { IfMatch = version };
        BlobDownloadResult result = (await blob.DownloadContentAsync(
            new BlobDownloadOptions { Conditions = match }, token)).Value;
        Require(result.Details.ETag == version && result.Content.ToMemory().Span.SequenceEqual(bytes));
        Stage = "media cleanup";
        Response deleted = await blob.DeleteAsync(conditions: match, cancellationToken: token);
        Require(deleted.Status == 202 && !await HasBlobAsync(blob, token));
        output.WriteLine("media verified");
    }

    internal static async Task<bool> HasRowAsync(TableClient table, string partition, string row, CancellationToken token)
    {
        try
        {
            await table.GetEntityAsync<TableEntity>(partition, row, select: ["RowKey"], cancellationToken: token);
            return true;
        }
        catch (RequestFailedException ex) when (ex.Status == 404 && ex.ErrorCode is "EntityNotFound" or "ResourceNotFound")
        {
            return false;
        }
    }

    internal static async Task<bool> HasBlobAsync(BlobClient blob, CancellationToken token)
    {
        try
        {
            await blob.GetPropertiesAsync(cancellationToken: token);
            return true;
        }
        catch (RequestFailedException ex) when (ex.Status == 404 && ex.ErrorCode == "BlobNotFound")
        {
            return false;
        }
    }

    internal static ETag Exact(ETag? value)
        => value is ETag tag && tag != default && tag != ETag.All && !string.IsNullOrWhiteSpace(tag.ToString())
            ? tag : throw new InvalidDataException();

    internal static void Require(bool valid)
    {
        if (!valid)
        {
            throw new InvalidDataException();
        }
    }
}
