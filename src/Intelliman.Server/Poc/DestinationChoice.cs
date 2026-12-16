using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.AspNetCore.Mvc;

namespace Intelliman.Server.Poc;

// IM-101 #7 / IM-102 #8. Export a private TEST configuration reference. No live route or send.
internal static class DestinationChoice
{
    public static void AddDestinationClient(this IServiceCollection services)
        => services.AddKeyedSingleton("poc-destinations", (_, _) => new HttpClient(new SocketsHttpHandler
        {
            AllowAutoRedirect = false,
            UseCookies = false,
            UseProxy = false
        })
        {
            Timeout = TimeSpan.FromSeconds(20),
            MaxResponseContentBufferSize = 4 * 1024 * 1024
        });

    public static void MapDestinationChoice(this WebApplication app, string sender, string host, string key,
        Func<HttpContext, bool> authorized)
    {
        foreach (string operation in new[] { "groups", "select" })
        {
            bool selection = operation == "select";
            app.MapMethods($"{sender}/{operation}", [selection ? "POST" : "GET"], async (HttpContext context,
                [FromKeyedServices("poc-destinations")] HttpClient client, CancellationToken token) =>
            {
                HttpRequest request = context.Request;
                string? grant = context.User.FindFirst("choose")?.Value;
                if (!authorized(context) || !OperatorProbe.IsKey(grant)
                    || request.Headers["X-Intelliman-Operation"].ToString() != operation
                    || (selection && request.Headers.Origin.ToString() != "https://" + host))
                {
                    return Results.StatusCode(403);
                }

                string? selected = null;
                if (selection)
                {
                    selected = await ConfirmationAsync(request, token);
                    if (selected is null)
                    {
                        return Results.StatusCode(400);
                    }
                }

                try
                {
                    return await ReadAsync(client, key, Convert.FromHexString(grant!), selected, token);
                }
                catch (Exception error) when (error is HttpRequestException or OperationCanceledException or JsonException)
                {
                    // Do not return provider details, identifiers, partial inventories or a stale result.
                    return Results.StatusCode(503);
                }
            });
        }
    }

    private static async Task<string?> ConfirmationAsync(HttpRequest request, CancellationToken token)
    {
        if (!request.HasJsonContentType() || request.ContentLength is not (>= 1 and <= 256))
        {
            return null;
        }

        try
        {
            using JsonDocument doc = await JsonDocument.ParseAsync(request.Body, cancellationToken: token);
            JsonElement body = doc.RootElement;
            if (body.ValueKind != JsonValueKind.Object || body.EnumerateObject().Count() != 2
                || !body.TryGetProperty("administratorsVerified", out JsonElement confirmed) || confirmed.ValueKind != JsonValueKind.True
                || !body.TryGetProperty("choice", out JsonElement choice) || choice.ValueKind != JsonValueKind.String)
            {
                return null;
            }

            string? value = choice.GetString();
            return OperatorProbe.IsKey(value) ? value : null;
        }
        catch (JsonException)
        {
            return null;
        }
    }

    private static async Task<IResult> ReadAsync(HttpClient client, string key, byte[] grant, string? selected,
        CancellationToken token)
    {
        // The supervisor verifies WORKING and checks the same sender before and after reading the full map.
        // A selection always performs a second, independent read.
        using HttpRequestMessage request = new(HttpMethod.Get, "http://127.0.0.1:3000/api/intelliman/destinations");
        request.Headers.Add("X-Api-Key", key);
        using HttpResponseMessage response = await client.SendAsync(request, token);
        if (response.StatusCode != HttpStatusCode.OK || response.Content.Headers.ContentType?.MediaType != "application/json")
        {
            return Results.StatusCode(503);
        }

        Entry?[]? entries = JsonSerializer.Deserialize<Entry?[]>(await response.Content.ReadAsByteArrayAsync(token),
            JsonSerializerOptions.Web);
        HashSet<string> bindings = new(StringComparer.Ordinal);
        if (entries is null || !entries.All(row => Valid(row, bindings)))
        {
            return Results.StatusCode(503);
        }

        // Group names are not unique. Do not let the operator choose between indistinguishable entries.
        var groups = entries.Select(row => row!).GroupBy(row => (row.Name, row.Size, row.Created));
        List<Candidate> choices = [];
        string? reference = null;
        foreach (var group in groups)
        {
            foreach (Entry row in group)
            {
                string? reason = row.Reason ?? (group.Count() == 1 ? null : "ambiguous");
                string? choice = null;
                if (reason is null)
                {
                    byte[] input = JsonSerializer.SerializeToUtf8Bytes(new { row.Binding, row.Name, row.Size, row.Created });
                    choice = Convert.ToHexStringLower(HMACSHA256.HashData(grant, input));
                    if (selected == choice)
                    {
                        reference = row.Binding;
                    }
                }

                choices.Add(new Candidate(row.Name, row.Size, row.Created, reason, choice));
            }
        }

        if (selected is null)
        {
            return Results.Json(choices);
        }

        return reference is null
            ? Results.StatusCode(409)
            : Results.File(Encoding.ASCII.GetBytes("test-sender-v1." + reference), "application/octet-stream",
                "intelliman-test-destination.txt");
    }

    private static bool Valid(Entry? row, HashSet<string> bindings)
    {
        if (row is null || row.Name is { Length: > 256 } || row.Created is <= 0 or > 253402300799 || row.Size is < 0)
        {
            return false;
        }

        if (row.Reason is null)
        {
            return !string.IsNullOrWhiteSpace(row.Name) && row.Size is >= 2 && OperatorProbe.IsKey(row.Binding)
                && bindings.Add(row.Binding!);
        }

        return row.Binding is null && row.Reason is "membership" or "administrators" or "restricted" or "community" or "unsupported" or "ambiguous";
    }

    private sealed record Entry(string? Name, int? Size, long? Created, string? Reason, string? Binding);
    private sealed record Candidate(string? Name, int? Size, long? Created, string? Reason, string? Choice);
}