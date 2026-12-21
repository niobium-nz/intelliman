using System.Net;
using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Mvc;

namespace Intelliman.Server.Poc;

// IM-110 (#16). Only the authenticated TEST operator may relay these two envelopes.
// No client-supplied grant, provider URL, file reference or unsealed group address.
internal static class SelectionTransfer
{
    private const string Client = "test-selection";

    public static void AddTransferClient(this IServiceCollection services)
        => services.AddKeyedSingleton(Client, (_, _) => new HttpClient(new SocketsHttpHandler
        {
            AllowAutoRedirect = false,
            UseCookies = false,
            UseProxy = false
        })
        {
            Timeout = TimeSpan.FromSeconds(22),
            MaxResponseContentBufferSize = 4096
        });

    public static void MapSelectionTransfer(this WebApplication app, string sender, string host, string key,
        Func<HttpContext, bool> authorized)
    {
        foreach (string operation in new[] { "transfer-preview", "transfer-release" })
        {
            bool preview = operation == "transfer-preview";
            app.MapPost($"{sender}/{operation}", async (HttpContext context,
                [FromKeyedServices(Client)] HttpClient client, CancellationToken token) =>
            {
                HttpRequest request = context.Request;
                string? grant = context.User.FindFirst("transfer")?.Value;
                var expires = context.Features.Get<IAuthenticateResultFeature>()?.AuthenticateResult?.Properties?.ExpiresUtc;
                TimeProvider clock = context.RequestServices.GetService<TimeProvider>() ?? TimeProvider.System;
                if (!authorized(context) || !OperatorProbe.IsKey(grant) || expires is null
                    || request.Headers.Origin.ToString() != "https://" + host
                    || request.Headers["X-Intelliman-Operation"].ToString() != operation
                    || expires <= clock.GetUtcNow().AddMinutes(preview ? 11 : 0))
                {
                    return Results.StatusCode(403);
                }

                if (!request.HasJsonContentType() || request.ContentLength is not (>= 1 and <= 1024))
                {
                    return Results.StatusCode(400);
                }

                JsonElement input;
                try
                {
                    using JsonDocument doc = await JsonDocument.ParseAsync(request.Body, cancellationToken: token);
                    input = doc.RootElement.Clone();
                }
                catch (JsonException)
                {
                    return Results.StatusCode(400);
                }
                if (!ValidInput(input, preview))
                {
                    return Results.StatusCode(400);
                }

                try
                {
                    using HttpRequestMessage relay = new(HttpMethod.Post, "http://127.0.0.1:3000/api/intelliman/" + operation);
                    relay.Headers.Add("X-Api-Key", key);
                    relay.Content = JsonContent.Create(new { grant, expires = expires.Value.ToUnixTimeMilliseconds(), input });
                    using HttpResponseMessage reply = await client.SendAsync(relay, token);
                    if (reply.StatusCode == HttpStatusCode.OK && reply.Content.Headers.ContentType?.MediaType == "application/json")
                    {
                        using JsonDocument doc = JsonDocument.Parse(await reply.Content.ReadAsByteArrayAsync(token));
                        if (ValidOutput(doc.RootElement, preview) && expires > clock.GetUtcNow() && !token.IsCancellationRequested)
                        {
                            return Results.Json(doc.RootElement.Clone());
                        }
                    }
                }
                catch (Exception error) when (error is HttpRequestException or OperationCanceledException or JsonException)
                {
                    // An interrupted release may already have consumed the comparison. Never replay it.
                }
                return Results.StatusCode(503);
            }).WithMetadata(new RequestSizeLimitAttribute(1024));
        }
    }

    private static bool Field(JsonElement obj, string field, string pattern = @"\A[0-9a-f]{64}\z")
        => obj.TryGetProperty(field, out var value) && value.ValueKind == JsonValueKind.String
            && Regex.IsMatch(value.GetString()!, pattern);

    private static bool ValidInput(JsonElement obj, bool preview)
        => obj.ValueKind == JsonValueKind.Object && obj.EnumerateObject().Count() == 2
            && (preview ? Field(obj, "locator") && Field(obj, "recipient", @"\A[A-Za-z0-9+/]{563}=\z")
                : Field(obj, "ticket") && Field(obj, "approval"));

    private static bool ValidOutput(JsonElement obj, bool preview)
    {
        if (obj.ValueKind != JsonValueKind.Object || obj.EnumerateObject().Count() != (preview ? 5 : 1)) return false;
        if (!preview) return Field(obj, "sealed", @"\A[A-Za-z0-9+/]{512}\z");
        return Field(obj, "ticket") && Field(obj, "tag")
            && Field(obj, "name", @"\A[^\p{Cc}\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]{1,256}\z")
            && obj.TryGetProperty("size", out var size) && size.ValueKind == JsonValueKind.Number
            && size.TryGetInt32(out int count) && count >= 2
            && obj.TryGetProperty("created", out var created)
            && (created.ValueKind == JsonValueKind.Null || created.ValueKind == JsonValueKind.Number
                && created.TryGetInt64(out long seconds) && seconds is >= 1 and <= 253402300799);
    }
}
