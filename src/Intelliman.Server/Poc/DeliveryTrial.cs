using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Intelliman.Core.Poc;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Mvc;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Poc;

// IM-106 #12. Fresh, fixed TEST payloads for the released client. F05 consent stays separate.
internal static class DeliveryTrial
{
    internal const int PreviewMinutes = 10;
    internal const string Text = "Intelliman TEST · IM-106\nKia ora from Sender A 🌿";
    internal const string Caption = "Intelliman TEST · IM-106 · Blue, green and gold";
    internal const string Png = "iVBORw0KGgoAAAANSUhEUgAAAPAAAACQCAMAAAABfxb6AAAACVBMVEUVTHkMlXb0tkFDD5jLAAAAgElEQVR42u3PAQEAAAgCIOv/6H4kPCABAAAAAAAAAAAAAHhqyggLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwv3hLeMsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwcI0DSYOHAZ8R/I4AAAAASUVORK5CYII=";
    private static readonly string Digest = Convert.ToHexStringLower(
        SHA256.HashData(Encoding.UTF8.GetBytes(string.Join('\0', Text, Caption, Png))));
    internal static readonly string Fixture = $"im106-v2-{PreviewMinutes * 60000}-{Digest}";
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
                    || request.Headers["X-Intelliman-Fixture"].ToString() != (queueRun.HasValue ? "" : Fixture)
                    || request.Headers["X-Intelliman-Operation"].ToString() != operation)
                {
                    return Results.StatusCode(403);
                }

                bool preview = operation == "preview";
                if (preview && !queueRun.HasValue)
                {
                    // Refuse a short window before requesting a ticket. Never renew a login here.
                    var expiry = context.Features.Get<IAuthenticateResultFeature>()?.AuthenticateResult?.Properties?.ExpiresUtc;
                    TimeProvider clock = context.RequestServices.GetService<TimeProvider>() ?? TimeProvider.System;
                    if (expiry is null || expiry.Value <= clock.GetUtcNow().AddMinutes(PreviewMinutes + 1))
                    {
                        return Results.Json(new { stage = "short-login" });
                    }
                }
                object? input = await InputAsync(request, preview, grant!, queueRun, token);
                if (input is null)
                {
                    return Results.StatusCode(400);
                }

                try
                {
                    string path = queueRun.HasValue ? "queue-" + operation : preview ? "adapter-preview" : "adapter-reserve";
                    using HttpRequestMessage relay = new(HttpMethod.Post, "http://127.0.0.1:3000/api/intelliman/" + path);
                    relay.Headers.Add("X-Api-Key", key);
                    relay.Content = JsonContent.Create(input);
                    using HttpResponseMessage reply = await client.SendAsync(relay, token);
                    if (reply.StatusCode == HttpStatusCode.OK && reply.Content.Headers.ContentType?.MediaType == "application/json")
                    {
                        Outcome? value = JsonSerializer.Deserialize<Outcome>(await reply.Content.ReadAsByteArrayAsync(token),
                            JsonSerializerOptions.Web);
                        if (!preview && !queueRun.HasValue && value is { Stage: "prepared", Storage: "present", Group: { Length: > 0 } group })
                        {
                            IWahaSender clientSender = context.RequestServices.GetRequiredService<IWahaSender>();
                            string stage = await SubmitAsync(clientSender, group, token);
                            return Results.Json(new { stage, storage = value.Storage });
                        }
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

    private static async Task<string> SubmitAsync(IWahaSender sender, string group, CancellationToken token)
    {
        // The supervisor has already consumed the preview and claimed both submissions.
        // Keep the destination private and never infer success from an uncertain call.
        string stage = "changed";
        try
        {
            if (await sender.GetStatusAsync(token) != WahaSessionState.Working) return stage;
            stage = "text-uncertain";
            await sender.SendTextAsync(group, Text, token);
            stage = "text-only";
            if (await sender.GetStatusAsync(token) != WahaSessionState.Working) return stage;
            stage = "image-uncertain";
            await sender.SendImageAsync(group, new WahaImage("image/png", Convert.FromBase64String(Png)), Caption, token);
            return "accepted";
        }
        catch (Exception error) when (error is WahaException or ArgumentException or OperationCanceledException)
        {
            return stage;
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
                return queueRun.HasValue ? new { grant, reference = value, run = queueRun.Value }
                    : new { grant, reference = value, previewMs = PreviewMinutes * 60000 };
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
        if (reply.Stage is "reserved" or "changed" || (!preview && queue && reply.Stage == "authorized"))
        {
            return Results.Json(new { reply.Stage, reply.Storage });
        }
        return Results.StatusCode(503);
    }

    private sealed record Outcome(string? Stage, string? Storage, string? Name, int? Size, long? Created, string? Ticket, string? Group);
}