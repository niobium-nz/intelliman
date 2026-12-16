using System.Net;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

internal sealed class DestinationFixture(string key) : HttpMessageHandler
{
    private const string Groups = "/operator/whatsapp/sender/groups";
    private const string Select = "/operator/whatsapp/sender/select";
    private const string Operation = "X-Intelliman-Operation";
    private readonly string binding = new('a', 64);
    private int calls;
    private string mode = "ok";
    private string previous = "";

    internal async Task ExerciseAsync(HttpClient client, HttpClient outsider)
    {
        outsider.DefaultRequestHeaders.Add(Operation, "groups");
        Assert.AreEqual(HttpStatusCode.Forbidden, (await outsider.GetAsync(Groups)).StatusCode);
        Assert.AreEqual(HttpStatusCode.Forbidden, (await client.GetAsync(Groups)).StatusCode);
        Assert.AreEqual(HttpStatusCode.MethodNotAllowed, (await client.GetAsync(Select)).StatusCode);
        client.DefaultRequestHeaders.Add(Operation, "groups");
        Assert.AreEqual(HttpStatusCode.Forbidden, (await client.GetAsync(Groups + "?return=all")).StatusCode);
        Assert.AreEqual(0, this.calls);
        using HttpResponseMessage list = await client.GetAsync(Groups);
        Assert.IsTrue(list.Headers.CacheControl!.NoStore);
        Assert.AreEqual(1, this.calls);
        string json = await list.Content.ReadAsStringAsync();
        Assert.IsFalse(json.Contains(this.binding) || json.Contains("participants") || json.Contains("binding"));
        JsonElement[] rows = JsonSerializer.Deserialize<JsonElement[]>(json)!;
        Assert.AreEqual(6, rows.Length);
        string choice = rows[0].GetProperty("choice").GetString()!;
        Assert.AreEqual(64, choice.Length);
        Assert.AreNotEqual(choice, rows[1].GetProperty("choice").GetString());
        Assert.AreEqual("ambiguous", rows[2].GetProperty("reason").GetString());
        Assert.AreEqual("ambiguous", rows[3].GetProperty("reason").GetString());
        Assert.AreEqual("restricted", rows[4].GetProperty("reason").GetString());
        Assert.AreEqual("ambiguous", rows[5].GetProperty("reason").GetString());
        Assert.IsTrue(rows.Skip(2).All(r => r.GetProperty("choice").ValueKind == JsonValueKind.Null));

        foreach (string invalid in new[] { "error", "missing", "timeout", "repeat", "malformed", "unknown", "unsafe" })
        {
            this.mode = invalid;
            using HttpResponseMessage failure = await client.GetAsync(Groups);
            Assert.AreEqual(HttpStatusCode.ServiceUnavailable, failure.StatusCode, invalid);
            Assert.AreEqual("", await failure.Content.ReadAsStringAsync());
        }

        this.mode = "ok";
        int before = this.calls;
        Task<HttpResponseMessage> Confirm(string selected) => client.PostAsync(Select, Json(new { choice = selected, administratorsVerified = true }));
        Assert.AreEqual(HttpStatusCode.Forbidden, (await Confirm(choice)).StatusCode);
        client.DefaultRequestHeaders.Remove(Operation);
        client.DefaultRequestHeaders.Add(Operation, "select");
        client.DefaultRequestHeaders.Add("Origin", "https://other.example");
        Assert.AreEqual(HttpStatusCode.Forbidden, (await Confirm(choice)).StatusCode);
        client.DefaultRequestHeaders.Remove("Origin");
        client.DefaultRequestHeaders.Add("Origin", client.BaseAddress!.GetLeftPart(UriPartial.Authority));
        foreach (HttpContent invalid in new HttpContent[]
        {
            new StringContent("text"),
            new StringContent("{broken", Encoding.UTF8, "application/json"),
            Json(new { choice, administratorsVerified = false }),
            Json(new { choice, administratorsVerified = true, destination = "arbitrary" }),
            Json(new { choice = new string('a', 257), administratorsVerified = true }),
            Json(new { choice = "not-a-handle", administratorsVerified = true })
        })
        {
            Assert.AreEqual(HttpStatusCode.BadRequest, (await client.PostAsync(Select, invalid)).StatusCode);
        }

        Assert.AreEqual(before, this.calls);
        Assert.AreEqual(HttpStatusCode.Conflict, (await Confirm(this.binding)).StatusCode);
        foreach (string changed in new[] { "changed", "size", "denied", "namesake" })
        {
            this.mode = changed;
            Assert.AreEqual(HttpStatusCode.Conflict, (await Confirm(choice)).StatusCode);
        }

        this.mode = "ok";
        using HttpResponseMessage export = await Confirm(choice);
        Assert.AreEqual(before + 6, this.calls);
        Assert.AreEqual(HttpStatusCode.OK, export.StatusCode);
        Assert.IsTrue(export.Headers.CacheControl!.NoStore);
        Assert.AreEqual("attachment", export.Content.Headers.ContentDisposition!.DispositionType);
        Assert.AreEqual("test-sender-v1." + this.binding, await export.Content.ReadAsStringAsync());
        this.previous = choice;
    }

    internal async Task RejectPreviousLoginAsync(HttpClient client)
    {
        client.DefaultRequestHeaders.Add(Operation, "select");
        client.DefaultRequestHeaders.Add("Origin", client.BaseAddress!.GetLeftPart(UriPartial.Authority));
        using HttpResponseMessage replay = await client.PostAsync(Select, Json(new { choice = this.previous, administratorsVerified = true }));
        Assert.AreEqual(HttpStatusCode.Conflict, replay.StatusCode);
    }

    private static StringContent Json(object body)
        => new(JsonSerializer.Serialize(body), Encoding.UTF8, "application/json");

    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
    {
        this.calls++;
        Assert.AreEqual("http://127.0.0.1:3000/api/intelliman/destinations", request.RequestUri!.AbsoluteUri);
        Assert.AreEqual(HttpMethod.Get, request.Method);
        Assert.IsTrue(request.Headers.GetValues("X-Api-Key").Single() == key);
        Assert.IsNull(request.Headers.Authorization);
        Assert.IsFalse(request.Headers.Contains("Cookie"));
        if (this.mode == "timeout")
        {
            throw new TaskCanceledException();
        }

        var rows = new[]
        {
            new { name = "TEST", size = this.mode == "size" ? 100 : 5, created = 100,
                binding = this.mode switch { "changed" => new string('f', 64), "denied" or "namesake" => null, _ => this.binding },
                reason = this.mode switch { "denied" => "administrators", "namesake" => "ambiguous", _ => null }, participants = "private" },
            new { name = "TEST", size = 6, created = 101, binding = (string?)(this.mode == "repeat" ? this.binding : new string('b',64)),
                reason = (string?)null, participants = "private" },
            new { name = "Other", size = 6, created = 100, binding = (string?)new string('c',64), reason = (string?)null, participants = "" },
            new { name = "Other", size = 6, created = 100, binding = (string?)new string('d',64), reason = (string?)null, participants = "" },
            new { name = "Staff", size = this.mode == "malformed" ? -1 : 3, created = 100,
                binding = this.mode == "unsafe" ? this.binding : null, reason = (string?)(this.mode == "unknown" ? "private" : "restricted"), participants = "" },
            new { name = "Te\u200Bam", size = 4, created = 100, binding = (string?)null, reason = (string?)"ambiguous", participants = "" }
        };
        if (this.mode == "namesake")
        {
            rows = [.. rows, new { name = "TE\u200BST", size = 5, created = 100, binding = (string?)null,
                reason = (string?)"ambiguous", participants = "" }];
        }

        return Task.FromResult(new HttpResponseMessage(this.mode == "missing" ? HttpStatusCode.ServiceUnavailable : HttpStatusCode.OK)
        {
            Content = this.mode == "error" ? Json("not an array") : JsonContent.Create(rows)
        });
    }
}