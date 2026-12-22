using Azure;
using Azure.Identity;
using Azure.Storage.Blobs;
using Azure.Storage.Blobs.Models;
using Intelliman.Contracts.Direct;
using System.Diagnostics;
using System.Net;
using System.Net.Http.Headers;
using System.Text.Json;

const string root = "/pilot";
const string storageEndpoint = "https://intellimanstdtest.blob.core.windows.net/intelliman-media";
const string publishEndpoint = "http://127.0.0.1:3500/v1.0/publish/intelliman-edge-queues/dispatchpostcommand";

string phase = "approved TEST fixture";
try
{
    if (args is ["offline", var path, var version, var destination])
    {
        Check(path, version, destination, false);
        Check(path, version, destination, true);
        Console.WriteLine("Exact TEST fixtures verified offline");
        return 0;
    }
    if (!OperatingSystem.IsLinux() || args.Length != 4 || args[0] != "TEST" || args[1] is not ("stage-image" or "publish-text" or "publish-image"))
        throw new InvalidOperationException();
    string op = args[1];
    bool image = op != "publish-text";
    (DispatchPostCommand command, byte[] body, byte[]? png) = Check(root, args[2], args[3], image);
    phase = "temporary TEST workload authentication";
    Guid tenant = Guid.Parse(Console.ReadLine() ?? "");
    Guid client = Guid.Parse(Console.ReadLine() ?? "");
    long expires = long.Parse(Console.ReadLine() ?? "");
    string jwt = Console.ReadLine() ?? "";
    if (tenant == Guid.Empty || client == Guid.Empty || tenant == client || jwt.Length < 100 || jwt.Length > 32_768
        || jwt.Count(c => c == '.') != 2 || Console.ReadLine() != null
        || expires - DateTimeOffset.UtcNow.ToUnixTimeSeconds() < 90)
        throw new InvalidOperationException();
    string credentials = Directory.CreateTempSubdirectory("intelliman-test-").FullName;
    try
    {
        string assertion = Path.Combine(credentials, "assertion");
        using (var s = new FileStream(assertion, new FileStreamOptions { Mode = FileMode.CreateNew, Access = FileAccess.Write,
                UnixCreateMode = UnixFileMode.UserRead | UnixFileMode.UserWrite }))
        using (var w = new StreamWriter(s)) w.Write(jwt);
        jwt = string.Empty;
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(70));
        if (op == "stage-image")
        {
            phase = "conditional write of the one private TEST dummy image";
            var cfg = new WorkloadIdentityCredentialOptions { TenantId = tenant.ToString(), ClientId = client.ToString(),
                TokenFilePath = assertion, DisableInstanceDiscovery = true };
            cfg.Retry.MaxRetries = 0;
            var blobOptions = new BlobClientOptions();
            blobOptions.Retry.MaxRetries = 0;
            var container = new BlobContainerClient(new Uri(storageEndpoint), new WorkloadIdentityCredential(cfg), blobOptions);
            MediaReference reference = command.Post.Media.Single();
            BlobClient blob = container.GetBlobClient(reference.BlobName);
            var saved = await blob.UploadAsync(BinaryData.FromBytes(png!), new BlobUploadOptions {
                Conditions = new BlobRequestConditions { IfNoneMatch = ETag.All },
                HttpHeaders = new BlobHttpHeaders { ContentType = "image/png" } }, limit.Token);
            phase = "byte-for-byte readback of the one private TEST dummy image";
            var fetched = await blob.DownloadContentAsync(new BlobDownloadOptions {
                Conditions = new BlobRequestConditions { IfMatch = saved.Value.ETag } }, limit.Token);
            reference.Verify(fetched.Value.Content.ToMemory().Span);
            if (!fetched.Value.Content.ToMemory().Span.SequenceEqual(png)) throw new InvalidDataException();
            Console.WriteLine("TEST dummy image stored once and reread exactly");
        }
        else
        {
            phase = "startup of genuine scoped Dapr TEST publisher";
            var spawn = new ProcessStartInfo("/pilot/daprd") { RedirectStandardOutput = true, RedirectStandardError = true };
            foreach (string arg in new[] {"--app-id", "intelliman-edge-test", "--resources-path", "/pilot/component",
                "--dapr-http-port", "3500", "--dapr-listen-addresses", "127.0.0.1", "--enable-metrics=false", "--log-level", "error"})
                spawn.ArgumentList.Add(arg);
            spawn.Environment.Clear();
            spawn.Environment["AZURE_TENANT_ID"] = tenant.ToString();
            spawn.Environment["AZURE_CLIENT_ID"] = client.ToString();
            spawn.Environment["AZURE_FEDERATED_TOKEN_FILE"] = assertion;
            spawn.Environment["HOME"] = "/tmp";
            using var dapr = Process.Start(spawn) ?? throw new InvalidOperationException();
            dapr.OutputDataReceived += (_, _) => {};
            dapr.ErrorDataReceived += (_, _) => {};
            dapr.BeginOutputReadLine();
            dapr.BeginErrorReadLine();
            try
            {
                using var handler = new SocketsHttpHandler { AllowAutoRedirect = false, UseCookies = false, UseProxy = false };
                using var http = new HttpClient(handler) { Timeout = TimeSpan.FromSeconds(12) };
                bool ready = false;
                for (var i = 0; i < 30; i++)
                {
                    if (dapr.HasExited) throw new InvalidOperationException();
                    try
                    {
                        using var check = await http.GetAsync("http://127.0.0.1:3500/v1.0/healthz/outbound", limit.Token);
                        if (check.IsSuccessStatusCode) { ready = true; break; }
                    }
                    catch (HttpRequestException ex) when (ex.HttpRequestError == HttpRequestError.ConnectionError) {}
                    await Task.Delay(1000, limit.Token);
                }
                if (!ready) throw new TimeoutException();
                phase = "one TEST queue publication; reconcile an uncertain result without retry";
                using var request = new HttpRequestMessage(HttpMethod.Post, publishEndpoint)
                    { Content = new ByteArrayContent(body) };
                request.Headers.ConnectionClose = true;
                request.Content.Headers.ContentType = new MediaTypeHeaderValue("application/json");
                using var result = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, limit.Token);
                if (result.StatusCode != HttpStatusCode.NoContent) throw new InvalidOperationException();
                Console.WriteLine(op == "publish-text" ? "TEST text command accepted once by Dapr" : "TEST image command accepted once by Dapr");
            }
            finally
            {
                if (!dapr.HasExited)
                {
                    dapr.Kill();
                    await dapr.WaitForExitAsync();
                }
            }
        }
    }
    finally
    {
        Directory.Delete(credentials, recursive: true);
    }
    return 0;
}
catch (Exception)
{
    Console.Error.WriteLine("STOP - " + phase + " unconfirmed; inspect, do not retry a write.");
    return 2;
}

static (DispatchPostCommand, byte[], byte[]?) Check(string path, string version, string destination, bool image)
{
    const string expected = "Intelliman TEST: please ignore";
    var settings = new JsonSerializerOptions(JsonSerializerDefaults.Web);
    byte[] wire = File.ReadAllBytes(Path.Combine(path, image ? "image.json" : "text.json"));
    var item = JsonSerializer.Deserialize<DispatchPostCommand>(wire, settings) ?? throw new InvalidDataException();
    if (item.ConfigurationVersion != version || item.RouteId != "direct-test"
        || item.Destinations.Count != 1 || item.Destinations[0].DestinationId != destination
        || item.Post.Source.Provider != SourceKind.WhatsApp || item.Post.Source.SourceId != "synthetic-test"
        || item.Post.Text != expected || item.Post.Permalink != null
        || !System.Text.RegularExpressions.Regex.IsMatch(item.Post.ProviderPostId,
            @"\Asynthetic-test-[0-9a-f]{32}-" + (image ? "image" : "text") + @"\z")
        || item.Post.Media.Count != (image ? 1 : 0)
        || !wire.AsSpan().SequenceEqual(JsonSerializer.SerializeToUtf8Bytes(item, settings)))
        throw new InvalidDataException();
    byte[]? png = image ? File.ReadAllBytes(Path.Combine(path, "dummy-test-image.png")) : null;
    if (png != null) item.Post.Media[0].Verify(png);
    return (item, wire, png);
}
