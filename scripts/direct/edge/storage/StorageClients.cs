// IM-111 (#17). The Mac and hosted probes share only the TEST storage transport.
using Azure.Core;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Azure.Storage.Blobs;
using Intelliman.Contracts.Direct;

namespace Intelliman.EdgeStorageCheck;

internal static partial class Program
{
    private const string Account = "intellimanstdtest";

    private static HttpClientHandler NoRedirectHandler() => new()
    {
        UseProxy = false, UseCookies = false, AllowAutoRedirect = false,
    };

    internal static StorageCheck CreateCheck(TokenCredential credential, HttpClientTransport transport, Guid id)
    {
        var (tables, media) = CreateClients(credential, transport);
        return new StorageCheck(tables, media, id);
    }

    internal static (TableServiceClient, BlobContainerClient) CreateClients(TokenCredential credential,
        HttpClientTransport transport)
    {
        TableServiceClient tables = new(new Uri($"https://{Account}.table.core.windows.net"), credential,
            new TableClientOptions { Retry = { MaxRetries = 0 }, Transport = transport });
        BlobServiceClient blobs = new(new Uri($"https://{Account}.blob.core.windows.net"), credential,
            new BlobClientOptions { Retry = { MaxRetries = 0 }, Transport = transport });
        return (tables, blobs.GetBlobContainerClient(MediaReference.Container));
    }

    internal static HttpClientTransport CreateTransport(HttpMessageHandler? inner = null)
        => new(new SingleAttemptHandler(inner ?? NoRedirectHandler()));

    internal static HttpClientTransport CreateReadOnlyTransport(HttpMessageHandler? inner = null)
        => new(new ReadOnlyHandler(inner ?? NoRedirectHandler()));

    internal sealed class ReadOnlyHandler(HttpMessageHandler inner) : DelegatingHandler(inner)
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
            => request.Method == HttpMethod.Get || request.Method == HttpMethod.Head
                ? base.SendAsync(request, token) : throw new InvalidDataException();
    }

    // A zero Azure retry budget alone does not stop SocketsHttpHandler from replaying
    // a bodyless DELETE on EOF. Use an explicit empty body and no 100-continue handshake.
    private sealed class SingleAttemptHandler(HttpMessageHandler inner) : DelegatingHandler(inner)
    {
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            if (request.Method != HttpMethod.Get && request.Method != HttpMethod.Head)
            {
                request.Version = System.Net.HttpVersion.Version11;
                request.VersionPolicy = HttpVersionPolicy.RequestVersionExact;
                request.Headers.ExpectContinue = false;
                request.Content ??= new ByteArrayContent([]);
            }
            HttpResponseMessage response = await base.SendAsync(request, token);
            // The Azure bearer policy can resubmit a request on an authentication
            // challenge independently of Retry.MaxRetries. Stop below that policy.
            if (response.StatusCode == System.Net.HttpStatusCode.Unauthorized)
            {
                response.Dispose();
                throw new InvalidDataException();
            }
            return response;
        }
    }
}
