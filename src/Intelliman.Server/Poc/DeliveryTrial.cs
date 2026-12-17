using System.Net;
using System.Text.Json;
using Microsoft.AspNetCore.Mvc;

namespace Intelliman.Server.Poc;

// IM-102 #8. One operator-controlled TEST trial. Both payloads are fixed in the reviewed image.
internal static class DeliveryTrial
{
    internal const string Text = "Intelliman TEST · Sender A\nKia ora 🌿";
    internal const string Caption = "Intelliman TEST · Tāmaki Makaurau 📷";
    internal const string Png = "iVBORw0KGgoAAAANSUhEUgAAAPAAAACQCAMAAAABfxb6AAAAD1BMVEUJLjn/++8mtZH/02/ydFeC9zWlAAABL0lEQVR42u3cSw7CMBBEQfO5/5lZAwmeKAjk6XoXsEpsIO4whiRJkqTTXZoGDAwMDAwMDAwM/Evw9WS3k91PBgwMDAwMDAwMDAwMDAwMDAwMDAx8DDxiwC9nNgdvHtsXvHtwU/CH/VBH8GQy1Q48HYk1Axdmca3ApSFgI/DWWRPx0uD9Y/bFK4M/rwx2xF3Ak0FCC/B0RbIpXhdcGc1siIFXAddWUe/iBuDilKoNuDoeWxw8DoMH8Jrg+iASGBgY+G/gI9vzZ7FPGBgYGNh3aWC/hz3x8EzLY9o0cNzNQ97dUt7tYdz9cN4CIG/jkbfiydtp5S3x8raWgWvavL104CI+8Z0Hr/EAAwMDAwMDAwMDAwMDAwMDAwN/B+wfxIGBgYGBgYGBgYHrYEmSJEnlHkNr3+uPGZwVAAAAAElFTkSuQmCC";
    private const string Prefix = "test-sender-v1.";

    public static void AddTrialClient(this IServiceCollection services)
        => services.AddKeyedSingleton("poc-trial", (_, _) => new HttpClient(new SocketsHttpHandler
        {
            AllowAutoRedirect = false,
            UseCookies = false,
            UseProxy = false
        })
        {
            Timeout = TimeSpan.FromSeconds(85),
            MaxResponseContentBufferSize = 4096
        });

    public static void MapDeliveryTrial(this WebApplication app, string sender, string host, string key,
        Func<HttpContext, bool> authorized)
    {
        foreach (string operation in new[] { "preview", "deliver" })
        {
            app.MapPost($"{sender}/{operation}", async (HttpContext context,
                [FromKeyedServices("poc-trial")] HttpClient client, CancellationToken token) =>
            {
                HttpRequest request = context.Request;
                string? grant = context.User.FindFirst("trial")?.Value;
                if (!authorized(context) || !OperatorProbe.IsKey(grant)
                    || request.Headers.Origin.ToString() != "https://" + host
                    || request.Headers["X-Intelliman-Operation"].ToString() != operation)
                {
                    return Results.StatusCode(403);
                }

                bool preview = operation == "preview";
                object? input = await InputAsync(request, preview, grant!, token);
                if (input is null)
                {
                    return Results.StatusCode(400);
                }

                try
                {
                    using HttpRequestMessage relay = new(HttpMethod.Post, "http://127.0.0.1:3000/api/intelliman/" + operation);
                    relay.Headers.Add("X-Api-Key", key);
                    relay.Content = JsonContent.Create(input);
                    using HttpResponseMessage reply = await client.SendAsync(relay, token);
                    if (reply.StatusCode == HttpStatusCode.OK && reply.Content.Headers.ContentType?.MediaType == "application/json")
                    {
                        Outcome? value = JsonSerializer.Deserialize<Outcome>(await reply.Content.ReadAsByteArrayAsync(token),
                            JsonSerializerOptions.Web);
                        return Result(value, preview);
                    }
                }
                catch (Exception error) when (error is HttpRequestException or OperationCanceledException or JsonException)
                {
                    // A timed out operation can already have posted. Never repeat it here.
                }
                return Results.StatusCode(503);
            }).WithMetadata(new RequestSizeLimitAttribute(256));
        }
    }

    private static async Task<object?> InputAsync(HttpRequest request, bool preview, string grant, CancellationToken token)
    {
        if (!request.HasJsonContentType() || request.ContentLength is not (>= 1 and <= 256))
        {
            return null;
        }
        try
        {
            using JsonDocument doc = await JsonDocument.ParseAsync(request.Body, cancellationToken: token);
            JsonElement item = doc.RootElement;
            if (item.ValueKind != JsonValueKind.Object || item.EnumerateObject().Count() != (preview ? 1 : 2)
                || !item.TryGetProperty(preview ? "reference" : "ticket", out JsonElement input)
                || input.ValueKind != JsonValueKind.String)
            {
                return null;
            }
            string value = input.GetString()!;
            if (preview)
            {
                return value.StartsWith(Prefix, StringComparison.Ordinal) && OperatorProbe.IsKey(value[Prefix.Length..])
                    && value == value.ToLowerInvariant() ? new { grant, reference = value } : null;
            }
            return OperatorProbe.IsKey(value) && item.TryGetProperty("confirmBothPosts", out JsonElement confirm)
                && confirm.ValueKind == JsonValueKind.True ? new { grant, ticket = value, Text, Caption, Png } : null;
        }
        catch (JsonException)
        {
            return null;
        }
    }

    private static IResult Result(Outcome? reply, bool preview)
    {
        if (reply?.Storage is not ("updated" or "present" or "unknown"))
        {
            return Results.StatusCode(503);
        }
        if (preview && reply.Stage == "preview" && OperatorProbe.IsKey(reply.Ticket)
            && reply.Name is { Length: > 0 and <= 256 } && !string.IsNullOrWhiteSpace(reply.Name)
            && reply.Size >= 2 && reply.Created is not (<= 0 or > 253402300799))
        {
            return Results.Json(new { reply.Stage, reply.Storage, reply.Name, reply.Size, reply.Created, reply.Ticket });
        }
        if (reply.Stage is "reserved" or "changed" || (!preview && reply.Stage is "text-uncertain" or "text-only" or "image-uncertain" or "accepted"))
        {
            return Results.Json(new { reply.Stage, reply.Storage });
        }
        return Results.StatusCode(503);
    }

    private sealed record Outcome(string? Stage, string? Storage, string? Name, int? Size, long? Created, string? Ticket);
}