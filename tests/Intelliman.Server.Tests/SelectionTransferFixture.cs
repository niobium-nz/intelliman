using System.Net;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

internal sealed class SelectionTransferFixture(string key) : HttpMessageHandler
{
    private const string Browser = "/operator/whatsapp/sender/";
    private string? grant;
    private int calls;
    private bool unsafeOutput;

    internal async Task CheckAsync(HttpClient browser, HttpClient outsider)
    {
        string host = browser.BaseAddress!.GetLeftPart(UriPartial.Authority);
        object preview = new { locator = new string('a',64), recipient = new string('A', 512) };
        object release = new { ticket = new string('b',64), approval = new string('c',64) };

        async Task<HttpResponseMessage> Post(HttpClient client, string op, object payload, string? origin)
        {
            using HttpRequestMessage request = new(HttpMethod.Post, Browser + op)
            {
                Content = new StringContent(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json")
            };
            request.Headers.Add("X-Intelliman-Operation", op);
            if (origin is not null) request.Headers.Add("Origin", origin);
            return await client.SendAsync(request);
        }

        using HttpResponseMessage page = await browser.GetAsync(Browser + "selection");
        Assert.AreEqual(HttpStatusCode.OK, page.StatusCode);
        Assert.AreEqual("no-referrer", page.Headers.GetValues("Referrer-Policy").Single());
        string source = await page.Content.ReadAsStringAsync();
        StringAssert.Contains(source, "mode:'same-origin', redirect:'error',");
        StringAssert.Contains(source, "referrerPolicy:'strict-origin',");

        Assert.AreEqual(HttpStatusCode.Forbidden, (await Post(outsider, "selection-preview", preview, host)).StatusCode);
        Assert.AreEqual(HttpStatusCode.Forbidden, (await Post(browser, "selection-preview", preview, "null")).StatusCode);
        Assert.AreEqual(HttpStatusCode.Forbidden, (await Post(browser, "selection-preview", preview, "https://other.example")).StatusCode);
        Assert.AreEqual(HttpStatusCode.Forbidden, (await Post(browser, "selection-release", release, null)).StatusCode);
        Assert.AreEqual(HttpStatusCode.BadRequest, (await Post(browser, "selection-preview",
            new { locator = new string('a',64), recipient = new string('A',512), grant = new string('a',64) }, host)).StatusCode);
        Assert.AreEqual(HttpStatusCode.MethodNotAllowed, (await browser.GetAsync(Browser + "selection-preview")).StatusCode);
        Assert.AreEqual(0, this.calls);

        using HttpResponseMessage shown = await Post(browser, "selection-preview", preview, host);
        Assert.AreEqual(HttpStatusCode.OK, shown.StatusCode);
        Assert.IsTrue(shown.Headers.CacheControl!.NoStore);
        using JsonDocument summary = JsonDocument.Parse(await shown.Content.ReadAsStringAsync());
        Assert.AreEqual("Synthetic TEST", summary.RootElement.GetProperty("name").GetString());
        Assert.AreEqual(3, summary.RootElement.GetProperty("size").GetInt32());
        Assert.AreEqual(5, summary.RootElement.EnumerateObject().Count());

        using HttpResponseMessage sealedReply = await Post(browser, "selection-release", release, host);
        Assert.AreEqual(HttpStatusCode.OK, sealedReply.StatusCode);
        Assert.IsTrue(sealedReply.Headers.CacheControl!.NoStore);
        using JsonDocument envelope = JsonDocument.Parse(await sealedReply.Content.ReadAsStringAsync());
        Assert.AreEqual(new string('Q', 512), envelope.RootElement.GetProperty("sealedValue").GetString());
        Assert.AreEqual(1, envelope.RootElement.EnumerateObject().Count());

        this.unsafeOutput = true;
        using HttpResponseMessage invalid = await Post(browser, "selection-release", release, host);
        Assert.AreEqual(HttpStatusCode.ServiceUnavailable, invalid.StatusCode);
        Assert.AreEqual("", await invalid.Content.ReadAsStringAsync());
        Assert.AreEqual(3, this.calls);
    }

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
    {
        this.calls++;
        Assert.AreEqual(HttpMethod.Post, request.Method);
        Assert.AreEqual("127.0.0.1", request.RequestUri!.Host);
        Assert.AreEqual(3000, request.RequestUri.Port);
        Assert.IsTrue(request.Headers.GetValues("X-Api-Key").Single() == key);
        Assert.IsNull(request.Headers.Authorization);
        Assert.IsFalse(request.Headers.Contains("Cookie"));
        using JsonDocument body = JsonDocument.Parse(await request.Content!.ReadAsStringAsync(token));
        string actual = body.RootElement.GetProperty("grant").GetString()!;
        Assert.AreEqual(64, actual.Length);
        Assert.IsTrue(actual.All(c => char.IsAsciiDigit(c) || c is >= 'a' and <= 'f'));
        this.grant ??= actual;
        Assert.AreEqual(this.grant, actual);
        Assert.AreEqual(3, body.RootElement.EnumerateObject().Count());

        object response;
        if (request.RequestUri.AbsolutePath == "/api/intelliman/selection-preview")
        {
            Assert.AreEqual(new string('a', 64), body.RootElement.GetProperty("locator").GetString());
            response = new { name = "Synthetic TEST", size = 3, created = 100,
                ticket = new string('b', 64), tag = new string('d', 64) };
        }
        else
        {
            Assert.AreEqual("/api/intelliman/selection-release", request.RequestUri.AbsolutePath);
            Assert.AreEqual(new string('c', 64), body.RootElement.GetProperty("approval").GetString());
            // The sidecar wire property is sealed; the public operator response is sealedValue.
            response = this.unsafeOutput
                ? new Dictionary<string, string> { ["sealed"] = new string('Q', 512), ["group"] = "1-1@g.us" }
                : new Dictionary<string, string> { ["sealed"] = new string('Q', 512) };
        }

        return new HttpResponseMessage(HttpStatusCode.OK) { Content = JsonContent.Create(response) };
    }
}
