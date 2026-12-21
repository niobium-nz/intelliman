using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.AspNetCore.Mvc;

namespace Intelliman.Server.Poc;

// IM-110 #16. One read-only TEST handoff: an operator sees a summary or encrypted envelope, never a raw address.
internal static class DestinationTransfer
{
    public static void MapDestinationTransfer(this WebApplication app, string sender, string host, string key,
        Func<HttpContext, bool> authorized)
    {
        foreach (string operation in new[] { "selection-preview", "selection-release" })
        {
            bool preview = operation == "selection-preview";
            app.MapPost($"{sender}/{operation}", async (HttpContext context,
                [FromKeyedServices("poc-destinations")] HttpClient client, CancellationToken token) =>
            {
                HttpRequest request = context.Request;
                string? grant = context.User.FindFirst("choose")?.Value;
                if (!authorized(context))
                {
                    return Results.StatusCode(403);
                }
                if (!OperatorProbe.IsKey(grant) || request.Headers["X-Intelliman-Operation"].ToString() != operation)
                {
                    return Rejected(context, operation, "operator-request", 403);
                }
                if (request.Headers.Origin.ToString() != "https://" + host)
                {
                    return Rejected(context, operation, "browser-origin", 403);
                }

                if (!request.HasJsonContentType() || request.ContentLength is not (>= 1 and <= 2048))
                {
                    return Rejected(context, operation, "body-framing", 400);
                }

                try
                {
                    using JsonDocument body = await JsonDocument.ParseAsync(request.Body, cancellationToken: token);
                    JsonElement input = body.RootElement;
                    object? parameters = preview
                        ? Exact(input, 2) && Hex(input, "locator") && WireBase64(Value(input, "recipient"), 384, 640, padded: true)
                            ? new { grant = grant!.ToLowerInvariant(), locator = Value(input, "locator"), recipient = Value(input, "recipient") }
                            : null
                        : Exact(input, 2) && Hex(input, "ticket") && Hex(input, "approval")
                            ? new { grant = grant!.ToLowerInvariant(), ticket = Value(input, "ticket"), approval = Value(input, "approval") }
                            : null;
                    if (parameters is null)
                    {
                        return Rejected(context, operation, "body-shape", 400);
                    }

                    using HttpRequestMessage upstream = new(HttpMethod.Post, "http://127.0.0.1:3000/api/intelliman/" + operation);
                    upstream.Headers.Add("X-Api-Key", key);
                    upstream.Content = JsonContent.Create(parameters);
                    using HttpResponseMessage result = await client.SendAsync(upstream, token);
                    if (result.StatusCode != HttpStatusCode.OK || result.Content.Headers.ContentType?.MediaType != "application/json")
                    {
                        return Rejected(context, operation, "linked-sender", 503);
                    }

                    byte[] output = await result.Content.ReadAsByteArrayAsync(token);
                    if (output.Length > 2048)
                    {
                        return Rejected(context, operation, "sender-response-size", 503);
                    }

                    using JsonDocument response = JsonDocument.Parse(output);
                    JsonElement value = response.RootElement;
                    if (preview && Exact(value, 5) && Hex(value, "ticket") && Hex(value, "tag")
                        && Value(value, "name") is { Length: >= 1 and <= 256 } name
                        && value.TryGetProperty("size", out JsonElement size) && size.ValueKind == JsonValueKind.Number
                        && size.TryGetInt32(out int count) && count >= 2
                        && value.TryGetProperty("created", out JsonElement created)
                        && (created.ValueKind == JsonValueKind.Null
                            || (created.ValueKind == JsonValueKind.Number && created.TryGetInt64(out long timestamp)
                                && timestamp is > 0 and <= 253402300799)))
                    {
                        return Results.Json(new { name, size = count,
                            created = created.ValueKind == JsonValueKind.Null ? (long?)null : created.GetInt64(),
                            ticket = Value(value, "ticket"), tag = Value(value, "tag") });
                    }

                    if (!preview && Exact(value, 1) && WireBase64(Value(value, "sealed"), 512, 512, padded: false))
                    {
                        return Results.Json(new { sealedValue = Value(value, "sealed") });
                    }
                }
                catch (Exception error) when (error is JsonException or HttpRequestException or OperationCanceledException)
                {
                    // Never return request envelopes, provider details, or a partial result.
                    return Rejected(context, operation, error is JsonException ? "json-parsing" : "loopback-unavailable", 503);
                }

                return Rejected(context, operation, "sender-response-shape", 503);
            });
        }
    }

    private static IResult Rejected(HttpContext context, string operation, string stage, int status)
    {
        // The browser receives only the original status. Logs contain fixed stage labels, never input or claims.
        context.RequestServices.GetRequiredService<ILoggerFactory>().CreateLogger("Intelliman.TEST.SelectionTransfer")
            .LogWarning("TEST selection {Operation} stopped at {Stage}.", operation, stage);
        return Results.StatusCode(status);
    }

    private static string? Value(JsonElement value, string key)
        => value.TryGetProperty(key, out JsonElement property) && property.ValueKind == JsonValueKind.String
            ? property.GetString() : null;

    private static bool Exact(JsonElement value, int count)
        => value.ValueKind == JsonValueKind.Object && value.EnumerateObject().Count() == count;

    private static bool Hex(JsonElement value, string key)
        => Value(value, key) is { Length: 64 } text && text.All(c => char.IsAsciiDigit(c) || c is >= 'a' and <= 'f');

    private static bool WireBase64(string? text, int min, int max, bool padded)
        => text is not null && text.Length >= min && text.Length <= max
            && text.All(c => char.IsAsciiLetterOrDigit(c) || c is '+' or '/' || (padded && c == '='));
}
