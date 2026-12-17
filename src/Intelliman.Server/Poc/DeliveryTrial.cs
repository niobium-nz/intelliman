using System.Net;
using System.Text.Json;
using Intelliman.Core.Poc;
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

    internal static string QueueText(Guid run) => TransportFixtureFactory.CreateDirect(run).Post.Text;

    public static void MapDeliveryTrial(this WebApplication app, string sender, string host, string key,
        Func<HttpContext, bool> authorized, Guid? queueRun)
    {
        foreach (string operation in new[] { "preview", queueRun.HasValue ? "authorize" : "deliver" })
        {
            app.MapPost($"{sender}/{operation}", async (HttpContext context,
                [FromKeyedServices("poc-trial")] HttpClient client, CancellationToken token) =>
            {
                HttpRequest request = context.Request;
                string? grant = context.User.FindFirst("trial")?.Value;
                // Cookies can be replaced by a second tab. A stale page must never
                // preview or authorize a different run from the one it displayed.
                if (!authorized(context) || !OperatorProbe.IsKey(grant)
                    || request.Headers.Origin.ToString() != "https://" + host
                    || request.Headers["X-Intelliman-Queue-Run"].ToString() != (queueRun?.ToString("D") ?? "")
                    || request.Headers["X-Intelliman-Operation"].ToString() != operation)
                {
                    return Results.StatusCode(403);
                }

                bool preview = operation == "preview";
                object? input = await InputAsync(request, preview, grant!, queueRun, token);
                if (input is null)
                {
                    return Results.StatusCode(400);
                }

                try
                {
                    string path = queueRun.HasValue ? "queue-" + operation : operation;
                    using HttpRequestMessage relay = new(HttpMethod.Post, "http://127.0.0.1:3000/api/intelliman/" + path);
                    relay.Headers.Add("X-Api-Key", key);
                    relay.Content = JsonContent.Create(input);
                    using HttpResponseMessage reply = await client.SendAsync(relay, token);
                    if (reply.StatusCode == HttpStatusCode.OK && reply.Content.Headers.ContentType?.MediaType == "application/json")
                    {
                        Outcome? value = JsonSerializer.Deserialize<Outcome>(await reply.Content.ReadAsByteArrayAsync(token),
                            JsonSerializerOptions.Web);
                        return Result(value, preview, queueRun.HasValue);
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

    private static async Task<object?> InputAsync(HttpRequest request, bool preview, string grant, Guid? queueRun, CancellationToken token)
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
                if (!value.StartsWith(Prefix, StringComparison.Ordinal) || !OperatorProbe.IsKey(value[Prefix.Length..])
                    || value != value.ToLowerInvariant()) return null;
                return queueRun.HasValue ? new { grant, reference = value, run = queueRun.Value } : new { grant, reference = value };
            }
            string consent = queueRun.HasValue ? "confirmQueuePost" : "confirmBothPosts";
            if (!OperatorProbe.IsKey(value) || !item.TryGetProperty(consent, out JsonElement confirm)
                || confirm.ValueKind != JsonValueKind.True) return null;
            return queueRun is Guid run ? new { grant, ticket = value, run, text = QueueText(run) }
                : new { grant, ticket = value, Text, Caption, Png };
        }
        catch (JsonException)
        {
            return null;
        }
    }

    private static IResult Result(Outcome? reply, bool preview, bool queue)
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
        if (reply.Stage is "reserved" or "changed" || (!preview && (queue ? reply.Stage == "authorized"
            : reply.Stage is "text-uncertain" or "text-only" or "image-uncertain" or "accepted")))
        {
            return Results.Json(new { reply.Stage, reply.Storage });
        }
        return Results.StatusCode(503);
    }

    private sealed record Outcome(string? Stage, string? Storage, string? Name, int? Size, long? Created, string? Ticket);
}