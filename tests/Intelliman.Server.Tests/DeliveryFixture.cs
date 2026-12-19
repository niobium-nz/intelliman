using System.Net;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

// Only synthetic logins and receipts. This handler never opens a network connection.
internal sealed class DeliveryFixture(string key, Guid? queueRun) : DelegatingHandler
{
    private const string Sender = "/operator/whatsapp/sender";
    private const string DisplayedFixture = "X-Intelliman-Fixture";
    private const string Digest = "621cd2ed538a3166dc017c463c98c9cacccb8dbc1471e151b514ca47a4f89f1a";
    internal const string CurrentFixture = "im106-v2-600000-" + Digest;
    private const string PreviousDigest = "7f9b4696305c317e8ee9e647bf8e8c92a0f80794107814574b7d4a58b1566829";
    private const string Operation = "X-Intelliman-Operation";
    private const string DisplayedRun = "X-Intelliman-Queue-Run";
    private readonly string reference = "test-sender-v1." + Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));
    private readonly string ticket = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));
    private string? grant;
    private string? expectedPng;
    private int requests;
    private int statusChecks;
    private readonly List<string> typedCalls = [];
    private const string Group = "123456789@g.us";
    private string stage = "preview";

    public async Task CheckAsync(HttpClient browser, HttpClient other, string html)
    {
        if (queueRun is Guid run)
        {
            StringAssert.Contains(html, "Authorize one queued text");
            StringAssert.Contains(html, "const previewMs = 120000;");
            StringAssert.Contains(html, $"const displayedRun = '{run:D}'");
            StringAssert.Contains(html, "'X-Intelliman-Queue-Run':displayedRun");
            StringAssert.Contains(WebUtility.HtmlDecode(html), $"Intelliman TEST · {run:D}\nKia ora 🌿");
            Assert.IsFalse(html.Contains("Send both IM-106 posts") || html.Contains("data:image/") || html.Contains("confirmBothPosts"));
        }
        else
        {
            StringAssert.Contains(html, "Send both IM-106 posts");
            StringAssert.Contains(html, "const previewMs = 600000;");
            StringAssert.Contains(html, "both posts. The preview expires in 10 minutes.");
            StringAssert.Contains(html, "if (!queue) heartbeat = setInterval(checkLink, 60000);");
            StringAssert.Contains(html, "clearInterval(heartbeat);");
            StringAssert.Contains(html, "Kia ora from Sender A 🌿");
            StringAssert.Contains(html, "IM-106 · Blue, green and gold");
            Assert.IsFalse(html.Contains("confirmQueuePost"));
        }
        Assert.IsFalse(html.Contains("Show pairing code") || html.Contains("innerHTML"));
        string origin = browser.BaseAddress!.GetLeftPart(UriPartial.Authority);
        var preview = new { this.reference };
        var delivery = new { this.ticket, confirmBothPosts = true };

        async Task Check(HttpClient client, string action, object payload, HttpStatusCode expected, string? status = null)
        {
            using StringContent input = new(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json");
            using HttpResponseMessage response = await client.PostAsync(Sender + "/" + action, input);
            Assert.AreEqual(expected, response.StatusCode);
            Assert.IsTrue(response.Headers.CacheControl!.NoStore);
            string body = await response.Content.ReadAsStringAsync();
            Assert.IsFalse(body.Contains(this.reference) || body.Contains(key) || body.Contains("private-") || body.Contains(Group));
            if (status is null)
            {
                Assert.AreEqual("", body);
                return;
            }
            using JsonDocument json = JsonDocument.Parse(body);
            JsonElement entry = json.RootElement;
            Assert.AreEqual(status, entry.GetProperty("stage").GetString());
            if (status == "preview")
            {
                Assert.AreEqual(this.ticket, entry.GetProperty("ticket").GetString());
                Assert.AreEqual("Lab", entry.GetProperty("name").GetString());
            }
            else
            {
                Assert.AreEqual(2, entry.EnumerateObject().Count());
            }
        }

        string action = queueRun.HasValue ? "authorize" : "deliver";
        other.DefaultRequestHeaders.Add(Operation, action);
        other.DefaultRequestHeaders.Add("Origin", origin);
        if (queueRun.HasValue) other.DefaultRequestHeaders.Add(DisplayedRun, queueRun.Value.ToString("D"));
        await Check(other, action, delivery, HttpStatusCode.Forbidden);
        Assert.AreEqual(HttpStatusCode.NotFound, (await browser.GetAsync("/dapr/subscribe")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await browser.PostAsync("/poc/receive", null)).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await browser.PostAsync(Sender + (queueRun.HasValue ? "/deliver" : "/authorize"), null)).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await browser.GetAsync(Sender + "/groups")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await browser.PostAsync(Sender + "/select", null)).StatusCode);
        Assert.AreEqual(HttpStatusCode.MethodNotAllowed, (await browser.GetAsync(Sender + "/" + action)).StatusCode);
        browser.DefaultRequestHeaders.Add(Operation, "qr");
        Assert.AreEqual(HttpStatusCode.Forbidden, (await browser.GetAsync(Sender + "/qr")).StatusCode);
        browser.DefaultRequestHeaders.Remove(Operation);
        browser.DefaultRequestHeaders.Add(Operation, "preview");
        await Check(browser, "preview", preview, HttpStatusCode.Forbidden);
        browser.DefaultRequestHeaders.Add("Origin", "https://other.example");
        await Check(browser, "preview", preview, HttpStatusCode.Forbidden);
        browser.DefaultRequestHeaders.Remove("Origin");
        browser.DefaultRequestHeaders.Add("Origin", origin);
        // Simulate a page left open across a revision change, using a fresh valid
        // cookie from the current run in another tab. Fail before any private call.
        browser.DefaultRequestHeaders.Add(DisplayedRun, Guid.NewGuid().ToString("D"));
        await Check(browser, "preview", preview, HttpStatusCode.Forbidden);
        browser.DefaultRequestHeaders.Remove(DisplayedRun);
        if (queueRun.HasValue)
        {
            await Check(browser, "preview", preview, HttpStatusCode.Forbidden);
            browser.DefaultRequestHeaders.Add(DisplayedRun, queueRun.Value.ToString("D"));
            browser.DefaultRequestHeaders.Add(DisplayedFixture, Digest);
            await Check(browser, "preview", preview, HttpStatusCode.Forbidden);
            browser.DefaultRequestHeaders.Remove(DisplayedFixture);
            Assert.IsFalse(html.Contains(Digest));
        }
        else
        {
            await Check(browser, "preview", preview, HttpStatusCode.Forbidden);
            foreach (string stale in new[] { PreviousDigest, Digest, "im106-v2-120000-" + Digest })
            {
                browser.DefaultRequestHeaders.Add(DisplayedFixture, stale);
                await Check(browser, "preview", preview, HttpStatusCode.Forbidden);
                browser.DefaultRequestHeaders.Remove(DisplayedFixture);
            }
            browser.DefaultRequestHeaders.Add(DisplayedFixture, CurrentFixture);
        }
        await Check(browser, action, delivery, HttpStatusCode.Forbidden);
        await Check(browser, "preview", new { reference = "invalid" }, HttpStatusCode.BadRequest);
        await Check(browser, "preview", new { reference = new string('a', 300) }, HttpStatusCode.BadRequest);
        await Check(browser, "preview", new { reference = true }, HttpStatusCode.BadRequest);
        using StringContent invalid = new("{", Encoding.UTF8, "application/json");
        Assert.AreEqual(HttpStatusCode.BadRequest, (await browser.PostAsync(Sender + "/preview", invalid)).StatusCode);
        Assert.AreEqual(0, this.requests);
        await Check(browser, "preview", preview, HttpStatusCode.OK, "preview");
        this.stage = "accepted";
        await Check(browser, "preview", preview, HttpStatusCode.ServiceUnavailable);

        browser.DefaultRequestHeaders.Remove(Operation);
        if (queueRun.HasValue)
        {
            browser.DefaultRequestHeaders.Add(Operation, "authorize");
            var approval = new { this.ticket, confirmQueuePost = true };
            int calls = this.requests;
            browser.DefaultRequestHeaders.Remove(DisplayedRun);
            await Check(browser, action, approval, HttpStatusCode.Forbidden);
            browser.DefaultRequestHeaders.Add(DisplayedRun, Guid.NewGuid().ToString("D"));
            await Check(browser, action, approval, HttpStatusCode.Forbidden);
            Assert.AreEqual(calls, this.requests);
            browser.DefaultRequestHeaders.Remove(DisplayedRun);
            browser.DefaultRequestHeaders.Add(DisplayedRun, queueRun.Value.ToString("D"));
            await Check(browser, action, delivery, HttpStatusCode.BadRequest);
            await Check(browser, action, new { this.ticket, confirmQueuePost = false }, HttpStatusCode.BadRequest);
            await Check(browser, action, new { this.ticket, confirmQueuePost = true, run = queueRun }, HttpStatusCode.BadRequest);
            await Check(browser, action, approval, HttpStatusCode.ServiceUnavailable);
            this.stage = "authorized";
            await Check(browser, action, approval, HttpStatusCode.OK, "authorized");
            return;
        }
        browser.DefaultRequestHeaders.Add(Operation, "deliver");
        browser.DefaultRequestHeaders.Remove(DisplayedFixture);
        await Check(browser, "deliver", delivery, HttpStatusCode.Forbidden);
        foreach (string stale in new[] { PreviousDigest, Digest, "im106-v2-120000-" + Digest })
        {
            browser.DefaultRequestHeaders.Add(DisplayedFixture, stale);
            await Check(browser, "deliver", delivery, HttpStatusCode.Forbidden);
            browser.DefaultRequestHeaders.Remove(DisplayedFixture);
        }
        Assert.AreEqual(2, this.requests);
        browser.DefaultRequestHeaders.Add(DisplayedFixture, CurrentFixture);
        StringAssert.Contains(html, $"const displayedFixture = '{CurrentFixture}'");
        StringAssert.Contains(html, "'X-Intelliman-Fixture':displayedFixture");
        await Check(browser, "deliver", new { this.ticket, confirmBothPosts = false }, HttpStatusCode.BadRequest);
        await Check(browser, "deliver", new { this.ticket, confirmBothPosts = true, text = "other" }, HttpStatusCode.BadRequest);
        await Check(browser, "deliver", new { this.ticket, confirmBothPosts = "true" }, HttpStatusCode.BadRequest);
        await Check(browser, "deliver", new { ticket = "other", confirmBothPosts = true }, HttpStatusCode.BadRequest);
        Assert.AreEqual(2, this.requests);
        foreach (string outcome in new[] { "changed", "reserved" })
        {
            this.stage = outcome;
            await Check(browser, "deliver", delivery, HttpStatusCode.OK, outcome);
        }
        foreach (string invalidStage in new[] { "preview", "accepted", "disconnect", "timeout", "private-error", "bad-storage", "redirect" })
        {
            this.stage = invalidStage;
            int before = this.requests;
            await Check(browser, "deliver", delivery, HttpStatusCode.ServiceUnavailable);
            Assert.AreEqual(before + 1, this.requests);
        }
        Assert.AreEqual(0, this.typedCalls.Count);
        foreach ((string mode, string expected, string[] calls) in new (string, string, string[])[]
        {
            ("unlinked", "changed", ["status"]),
            ("wrong-group", "text-uncertain", ["status", "sendText"]),
            ("text-lost", "text-uncertain", ["status", "sendText"]),
            ("stopped", "text-only", ["status", "sendText", "status"]),
            ("photo-lost", "image-uncertain", ["status", "sendText", "status", "sendImage"]),
            ("ready", "accepted", ["status", "sendText", "status", "sendImage"])
        })
        {
            this.stage = mode;
            this.typedCalls.Clear();
            this.statusChecks = 0;
            await Check(browser, "deliver", delivery, HttpStatusCode.OK, expected);
            CollectionAssert.AreEqual(calls, this.typedCalls);
        }
    }

    private async Task<HttpResponseMessage> TypedResponseAsync(HttpRequestMessage request, CancellationToken token)
    {
        if (request.RequestUri!.AbsolutePath == "/api/sessions/default")
        {
            Assert.AreEqual(HttpMethod.Get, request.Method);
            this.typedCalls.Add("status");
            this.statusChecks++;
            string state = this.stage == "unlinked" || (this.stage == "stopped" && this.statusChecks > 1)
                ? "STOPPED" : "WORKING";
            return new(HttpStatusCode.OK) { Content = JsonContent.Create(new { name = "default", status = state }) };
        }
        Assert.AreEqual(HttpMethod.Post, request.Method);
        JsonElement payload = await request.Content!.ReadFromJsonAsync<JsonElement>(token);
        Assert.AreEqual(Group, payload.GetProperty("chatId").GetString());
        Assert.AreEqual("default", payload.GetProperty("session").GetString());
        if (request.RequestUri.AbsolutePath == "/api/sendText")
        {
            this.typedCalls.Add("sendText");
            Assert.AreEqual("Intelliman TEST · IM-106\nKia ora from Sender A 🌿", payload.GetProperty("text").GetString());
            Assert.IsFalse(payload.GetProperty("linkPreview").GetBoolean());
            if (this.stage == "text-lost") throw new HttpRequestException();
        }
        else
        {
            this.typedCalls.Add("sendImage");
            Assert.AreEqual("/api/sendImage", request.RequestUri.AbsolutePath);
            Assert.AreEqual("Intelliman TEST · IM-106 · Blue, green and gold", payload.GetProperty("caption").GetString());
            JsonElement image = payload.GetProperty("file");
            Assert.AreEqual("image/png", image.GetProperty("mimetype").GetString());
            Assert.AreEqual("image.png", image.GetProperty("filename").GetString());
            Assert.AreEqual(this.expectedPng, image.GetProperty("data").GetString());
            if (this.stage == "photo-lost") throw new HttpRequestException();
        }
        string remoteJid = this.stage == "wrong-group" ? "999@g.us" : Group;
        return new(HttpStatusCode.OK)
        {
            Content = JsonContent.Create(new { key = new { fromMe = true, remoteJid, id = "private-" + request.RequestUri.AbsolutePath.Split('/').Last() } })
        };
    }

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
    {
        Assert.AreEqual(key, request.Headers.GetValues("X-Api-Key").Single());
        Assert.AreEqual("http://127.0.0.1:3000", request.RequestUri!.GetLeftPart(UriPartial.Authority));
        if (!request.RequestUri.AbsolutePath.StartsWith("/api/intelliman/", StringComparison.Ordinal))
        {
            Assert.IsNull(queueRun);
            return await this.TypedResponseAsync(request, cancellationToken);
        }
        this.requests++;
        Assert.AreEqual(HttpMethod.Post, request.Method);
        JsonElement data = await request.Content!.ReadFromJsonAsync<JsonElement>(cancellationToken);
        this.grant ??= data.GetProperty("grant").GetString();
        Assert.AreEqual(64, this.grant!.Length);
        Assert.AreEqual(this.grant, data.GetProperty("grant").GetString());
        if (queueRun is Guid run)
        {
            Assert.AreEqual(run, data.GetProperty("run").GetGuid());
            if (request.RequestUri!.AbsoluteUri == "http://127.0.0.1:3000/api/intelliman/queue-preview")
            {
                Assert.AreEqual(3, data.EnumerateObject().Count());
                Assert.AreEqual(this.reference, data.GetProperty("reference").GetString());
            }
            else
            {
                Assert.AreEqual("http://127.0.0.1:3000/api/intelliman/queue-authorize", request.RequestUri.AbsoluteUri);
                Assert.AreEqual(4, data.EnumerateObject().Count());
                Assert.AreEqual(this.ticket, data.GetProperty("ticket").GetString());
                Assert.AreEqual($"Intelliman TEST · {run:D}\nKia ora 🌿", data.GetProperty("text").GetString());
            }
        }
        else if (request.RequestUri!.AbsoluteUri == "http://127.0.0.1:3000/api/intelliman/adapter-preview")
        {
            Assert.AreEqual(3, data.EnumerateObject().Count());
            Assert.AreEqual(600000, data.GetProperty("previewMs").GetInt32());
            Assert.AreEqual(this.reference, data.GetProperty("reference").GetString());
        }
        else
        {
            Assert.AreEqual("http://127.0.0.1:3000/api/intelliman/adapter-reserve", request.RequestUri.AbsoluteUri);
            Assert.AreEqual(5, data.EnumerateObject().Count());
            Assert.AreEqual(this.ticket, data.GetProperty("ticket").GetString());
            this.expectedPng = data.GetProperty("png").GetString();
            string material = string.Join('\0', new[] { "text", "caption", "png" }.Select(k => data.GetProperty(k).GetString()));
            Assert.AreEqual(Digest,
                Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(material))));
        }
        if (this.stage is "ready" or "unlinked" or "stopped" or "wrong-group" or "text-lost" or "photo-lost")
        {
            return new(HttpStatusCode.OK)
            {
                Content = JsonContent.Create(new { stage = "prepared", group = Group, storage = "present" })
            };
        }
        if (this.stage == "timeout") throw new TaskCanceledException();
        if (this.stage == "disconnect") throw new HttpRequestException();
        return new HttpResponseMessage(this.stage == "redirect" ? HttpStatusCode.Redirect : HttpStatusCode.OK)
        {
            Content = JsonContent.Create(new { stage = this.stage, storage = this.stage == "bad-storage" ? "private-description" : "present",
                name = "Lab", size = 4, created = 1234, this.ticket, extra = "private-vendor" })
        };
    }
}