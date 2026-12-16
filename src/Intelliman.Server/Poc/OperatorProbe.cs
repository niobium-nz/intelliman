using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
using Microsoft.AspNetCore.Mvc;

namespace Intelliman.Server.Poc;

// IM-102. Private TEST-only, read-only observer. Session creation and ownership stay with the local runtime.
internal static class OperatorProbe
{
    private const string Section = "Intelliman:OperatorProbe";

    public static void AddOperatorClient(this IServiceCollection services)
        => services.AddKeyedSingleton("poc-waha", (_, _) => new HttpClient(new SocketsHttpHandler
        {
            AllowAutoRedirect = false,
            UseCookies = false,
            UseProxy = false
        })
        {
            Timeout = TimeSpan.FromSeconds(4),
            MaxResponseContentBufferSize = 256 * 1024
        });

    public static bool MapOperatorProbe(this WebApplication app, HostProfile profile)
    {
        if (!app.Configuration.GetValue<bool>($"{Section}:Enabled"))
        {
            return false;
        }

        bool reader = profile.Role == HostRole.Edge && profile.WhatsAppWatcherConfigured && !profile.FacebookPageWatcherConfigured;
        if (profile.Environment != DeploymentEnvironment.Test || (!reader && profile.Role != HostRole.Dispatcher)
            || app.Configuration["Intelliman:TransportProbeRunId"] is not null)
        {
            throw new InvalidOperationException("The operator probe requires an isolated TEST Dispatcher or WhatsApp-only Edge.");
        }

        string? access = app.Configuration[$"{Section}:AccessToken"];
        string? apiKey = app.Configuration[$"{Section}:WahaKey"];
        if (!IsKey(access) || !IsKey(apiKey) || access == apiKey)
        {
            throw new InvalidOperationException("Two independent random TEST credentials are required.");
        }

        string alias = reader ? "reader" : "sender";
        byte[] expected = Encoding.ASCII.GetBytes($"Bearer {access}");
        foreach (string operation in new[] { "status", "qr" })
        {
            app.MapGet($"/operator/whatsapp/{alias}/{operation}", async (HttpContext context,
                [FromKeyedServices("poc-waha")] HttpClient client, CancellationToken token) =>
            {
                context.Response.Headers.CacheControl = "private, no-store";
                context.Response.Headers.Pragma = "no-cache";
                context.Response.Headers.XContentTypeOptions = "nosniff";
                string supplied = context.Request.Headers.Authorization.ToString();
                if (context.Connection.RemoteIpAddress is not IPAddress peer || !IPAddress.IsLoopback(peer)
                    || context.Request.QueryString.HasValue || supplied.Length != expected.Length
                    || !CryptographicOperations.FixedTimeEquals(Encoding.UTF8.GetBytes(supplied), expected))
                {
                    return Results.StatusCode(403);
                }

                return await ObserveAsync(client, apiKey!, operation, token);
            });
        }

        return true;
    }

    internal static bool IsKey(string? value)
        => value is { Length: 64 } && value.All(char.IsAsciiHexDigit);

    internal static async Task<IResult> ObserveAsync(HttpClient client, string apiKey, string operation, CancellationToken token)
    {
        try
        {
            return await ReadAsync(client, apiKey, operation, token);
        }
        catch (Exception error) when (error is HttpRequestException or OperationCanceledException or JsonException)
        {
            // The sidecar may still be starting, handing off its volume or unavailable.
            return Results.StatusCode(503);
        }
    }

    internal static async Task<string?> ReadStatusAsync(HttpClient client, string apiKey, CancellationToken token)
    {
        using HttpRequestMessage request = LocalRequest("sessions/default", apiKey, "application/json");
        using HttpResponseMessage response = await client.SendAsync(request, token);
        if (response.StatusCode is HttpStatusCode.NotFound or HttpStatusCode.ServiceUnavailable)
        {
            return null;
        }

        if (response.StatusCode != HttpStatusCode.OK)
        {
            throw new HttpRequestException("Unexpected session response.");
        }

        using JsonDocument data = JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync(token));
        JsonElement root = data.RootElement;
        if (root.ValueKind != JsonValueKind.Object
            || !root.TryGetProperty("name", out JsonElement name) || name.ValueKind != JsonValueKind.String || !name.ValueEquals("default")
            || !root.TryGetProperty("status", out JsonElement value) || value.ValueKind != JsonValueKind.String
            || value.GetString() is not ("STARTING" or "STOPPED" or "SCAN_QR_CODE" or "WORKING" or "FAILED"))
        {
            throw new JsonException("Unexpected session identity or status.");
        }

        return value.GetString();
    }

    private static async Task<IResult> ReadAsync(HttpClient client, string apiKey, string operation, CancellationToken token)
    {
        string? status = await ReadStatusAsync(client, apiKey, token);
        if (status is null)
        {
            return Results.StatusCode(503);
        }

        if (operation == "status")
        {
            return Results.Json(new { status });
        }

        if (status != "SCAN_QR_CODE")
        {
            return Results.StatusCode(409);
        }

        using HttpRequestMessage qr = LocalRequest("default/auth/qr", apiKey, "image/png");
        using HttpResponseMessage png = await client.SendAsync(qr, token);
        if (png.StatusCode != HttpStatusCode.OK || png.Content.Headers.ContentType?.MediaType != "image/png")
        {
            return Results.StatusCode(503);
        }

        byte[] image = await png.Content.ReadAsByteArrayAsync(token);
        if (image.Length <= 8 || !image.AsSpan(0, 8).SequenceEqual(new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 }))
        {
            return Results.StatusCode(503);
        }

        return Results.Bytes(image, "image/png");
    }

    private static HttpRequestMessage LocalRequest(string path, string key, string accept)
    {
        HttpRequestMessage request = new(HttpMethod.Get, $"http://127.0.0.1:3000/api/{path}");
        request.Headers.Add("X-Api-Key", key);
        request.Headers.Add("Accept", accept);
        return request;
    }
}