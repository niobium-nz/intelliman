using System.Net;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

// Only synthetic logins and receipts. This handler never opens a network connection.
internal sealed class DeliveryFixture(string key) : HttpMessageHandler
{
    private const string Sender = "/operator/whatsapp/sender";
    private const string Operation = "X-Intelliman-Operation";
    private readonly string reference = "test-sender-v1." + Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));
    private readonly string ticket = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));
    private string? grant;
    private int requests;
    private string stage = "preview";

    public async Task CheckAsync(HttpClient browser, HttpClient other, string html)
    {
        StringAssert.Contains(html, "Send both TEST posts");
        StringAssert.Contains(html, "Kia ora 🌿");
        StringAssert.Contains(html, "Tāmaki Makaurau 📷");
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
            Assert.IsFalse(body.Contains(this.reference) || body.Contains(key) || body.Contains("private-"));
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

        other.DefaultRequestHeaders.Add(Operation, "deliver");
        other.DefaultRequestHeaders.Add("Origin", origin);
        await Check(other, "deliver", delivery, HttpStatusCode.Forbidden);
        Assert.AreEqual(HttpStatusCode.NotFound, (await browser.GetAsync(Sender + "/groups")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await browser.PostAsync(Sender + "/select", null)).StatusCode);
        Assert.AreEqual(HttpStatusCode.MethodNotAllowed, (await browser.GetAsync(Sender + "/deliver")).StatusCode);
        browser.DefaultRequestHeaders.Add(Operation, "qr");
        Assert.AreEqual(HttpStatusCode.Forbidden, (await browser.GetAsync(Sender + "/qr")).StatusCode);
        browser.DefaultRequestHeaders.Remove(Operation);
        browser.DefaultRequestHeaders.Add(Operation, "preview");
        await Check(browser, "preview", preview, HttpStatusCode.Forbidden);
        browser.DefaultRequestHeaders.Add("Origin", "https://other.example");
        await Check(browser, "preview", preview, HttpStatusCode.Forbidden);
        browser.DefaultRequestHeaders.Remove("Origin");
        browser.DefaultRequestHeaders.Add("Origin", origin);
        await Check(browser, "deliver", delivery, HttpStatusCode.Forbidden);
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
        browser.DefaultRequestHeaders.Add(Operation, "deliver");
        await Check(browser, "deliver", new { this.ticket, confirmBothPosts = false }, HttpStatusCode.BadRequest);
        await Check(browser, "deliver", new { this.ticket, confirmBothPosts = true, text = "other" }, HttpStatusCode.BadRequest);
        await Check(browser, "deliver", new { this.ticket, confirmBothPosts = "true" }, HttpStatusCode.BadRequest);
        await Check(browser, "deliver", new { ticket = "other", confirmBothPosts = true }, HttpStatusCode.BadRequest);
        Assert.AreEqual(2, this.requests);
        foreach (string outcome in new[] { "changed", "reserved", "text-only", "text-uncertain", "image-uncertain", "accepted" })
        {
            this.stage = outcome;
            await Check(browser, "deliver", delivery, HttpStatusCode.OK, outcome);
        }
        foreach (string invalidStage in new[] { "preview", "disconnect", "timeout", "private-error", "bad-storage", "redirect" })
        {
            this.stage = invalidStage;
            int before = this.requests;
            await Check(browser, "deliver", delivery, HttpStatusCode.ServiceUnavailable);
            Assert.AreEqual(before + 1, this.requests);
        }
    }

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
    {
        this.requests++;
        Assert.AreEqual(HttpMethod.Post, request.Method);
        Assert.AreEqual(key, request.Headers.GetValues("X-Api-Key").Single());
        JsonElement data = await request.Content!.ReadFromJsonAsync<JsonElement>(cancellationToken);
        this.grant ??= data.GetProperty("grant").GetString();
        Assert.AreEqual(64, this.grant!.Length);
        Assert.AreEqual(this.grant, data.GetProperty("grant").GetString());
        if (request.RequestUri!.AbsoluteUri == "http://127.0.0.1:3000/api/intelliman/preview")
        {
            Assert.AreEqual(2, data.EnumerateObject().Count());
            Assert.AreEqual(this.reference, data.GetProperty("reference").GetString());
        }
        else
        {
            Assert.AreEqual("http://127.0.0.1:3000/api/intelliman/deliver", request.RequestUri.AbsoluteUri);
            Assert.AreEqual(5, data.EnumerateObject().Count());
            Assert.AreEqual(this.ticket, data.GetProperty("ticket").GetString());
            string material = string.Join('\0', new[] { "text", "caption", "png" }.Select(k => data.GetProperty(k).GetString()));
            Assert.AreEqual("7f9b4696305c317e8ee9e647bf8e8c92a0f80794107814574b7d4a58b1566829",
                Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(material))));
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