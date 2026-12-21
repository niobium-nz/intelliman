using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

// IM-110 (#16). Exercise the actual Entra middleware with the simulated identity provider.
internal sealed class TransferFixture(string key) : HttpMessageHandler
{
    private const string Sender = "/operator/whatsapp/sender";
    private const string Preview = "transfer-preview";
    private const string Release = "transfer-release";
    private const string Operation = "X-Intelliman-Operation";
    private readonly string ticket = new('a', 64);
    private int calls;
    private string? grant;
    private long expires;
    private string? reply;
    private Action? after;

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
    {
        calls++;
        Assert.AreEqual(HttpMethod.Post, request.Method);
        Assert.AreEqual(key, request.Headers.GetValues("X-Api-Key").Single());
        Assert.IsFalse(request.Headers.Contains("Cookie"));
        Assert.IsNull(request.Headers.Authorization);
        string text = await request.Content!.ReadAsStringAsync(token);
        using var body = JsonDocument.Parse(text);
        JsonElement root = body.RootElement;
        Assert.AreEqual(3, root.EnumerateObject().Count());
        var input = root.GetProperty("input");
        string op = input.TryGetProperty("locator", out _) ? Preview : Release;
        Assert.AreEqual("http://127.0.0.1:3000/api/intelliman/" + op, request.RequestUri!.OriginalString);
        Assert.AreEqual(2, input.EnumerateObject().Count());
        string value = root.GetProperty("grant").GetString()!;
        long end = root.GetProperty("expires").GetInt64();
        Assert.IsTrue(value.Length == 64 && value.All(char.IsAsciiHexDigitLower));
        Assert.AreNotEqual(key, value);
        if (grant == null)
        {
            grant = value;
            expires = end;
            long remaining = end - DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
            Assert.IsTrue(remaining is > 840000 and <= 901000);
        }
        Assert.AreEqual(grant, value);
        Assert.AreEqual(expires, end);
        after?.Invoke();
        if (reply == "timeout") throw new TaskCanceledException("provider detail");
        return new HttpResponseMessage(reply == "busy" ? HttpStatusCode.ServiceUnavailable : HttpStatusCode.OK)
        {
            Content = new StringContent(reply!, Encoding.UTF8, "application/json")
        };
    }

    public async Task CheckAsync(HttpClient browser, HttpClient outsider, string html, Action<int> advance)
    {
        StringAssert.Contains(html, "Sender A destination");
        StringAssert.Contains(html, "window.opener");
        StringAssert.Contains(html, "intelliman-test-transfer-v1");
        Assert.IsFalse(new[] { "type=\"file\"", "localStorage", "sendText", "scan a QR", "/deliver" }.Any(html.Contains));
        foreach (string route in new[] { "select", "preview", "authorize", "deliver" })
        {
            Assert.AreEqual(HttpStatusCode.NotFound, (await browser.PostAsync(Sender + "/" + route, null)).StatusCode);
        }
        Assert.AreEqual(HttpStatusCode.NotFound, (await browser.GetAsync(Sender + "/groups")).StatusCode);
        using var qr = new HttpRequestMessage(HttpMethod.Get, Sender + "/qr");
        qr.Headers.Add(Operation, "qr");
        Assert.AreEqual(HttpStatusCode.Forbidden, (await browser.SendAsync(qr)).StatusCode);
        using RSA rsa = RSA.Create(3072);
        string preview = JsonSerializer.Serialize(new { locator = ticket, recipient = Convert.ToBase64String(rsa.ExportSubjectPublicKeyInfo()) });
        string decision = JsonSerializer.Serialize(new { ticket, approval = new string('1', 64) });

        async Task<string> Invoke(HttpStatusCode expected, string op, string data, HttpClient? caller = null,
            string? origin = null, string? operation = null, string content = "application/json")
        {
            using HttpRequestMessage request = new(HttpMethod.Post, Sender + "/" + op);
            request.Headers.Add("Origin", origin ?? browser.BaseAddress!.GetLeftPart(UriPartial.Authority));
            request.Headers.Add(Operation, operation ?? op);
            request.Content = new StringContent(data, Encoding.UTF8, content);
            using var response = await (caller ?? browser).SendAsync(request);
            Assert.AreEqual(expected, response.StatusCode);
            Assert.IsTrue(response.Headers.CacheControl!.NoStore);
            string body = await response.Content.ReadAsStringAsync();
            if (expected != HttpStatusCode.OK) Assert.AreEqual("", body);
            Assert.IsFalse(body.Contains(key) || grant != null && body.Contains(grant));
            return body;
        }

        await Invoke(HttpStatusCode.Forbidden, Preview, preview, outsider);
        await Invoke(HttpStatusCode.Forbidden, Release, decision, outsider);
        await Invoke(HttpStatusCode.Forbidden, Preview, preview, origin: "https://other.invalid");
        await Invoke(HttpStatusCode.Forbidden, Preview, preview, operation: Release);
        await Invoke(HttpStatusCode.BadRequest, Preview, preview, content: "text/plain");
        foreach (string invalid in new[] { "", "[]", "{", "null", decision, new string('0', 1025),
            preview.Replace(ticket, "short"), preview.Replace("recipient", "grant"),
            preview.Insert(1, "\"locator\":\"duplicate\","), "{\"reference\":\"private\"}" })
            await Invoke(HttpStatusCode.BadRequest, Preview, invalid);
        await Invoke(HttpStatusCode.BadRequest, Release, preview);
        advance(5);
        await Invoke(HttpStatusCode.Forbidden, Preview, preview);
        advance(0);
        Assert.AreEqual(0, calls);

        reply = JsonSerializer.Serialize(new { name = "Synthetic", size = 4, created = 1711111111, ticket, tag = ticket });
        Assert.AreEqual(reply, await Invoke(HttpStatusCode.OK, Preview, preview));
        reply = JsonSerializer.Serialize(new { name = "Synthetic", size = 4, created = (long?)null, ticket, tag = ticket });
        Assert.AreEqual(reply, await Invoke(HttpStatusCode.OK, Preview, preview));
        foreach (string invalid in new[] { reply.Insert(1, "\"id\":\"private\","), reply.Replace("Synthetic", "line\\nname"),
            reply.Replace("null", "-1"), "timeout", "busy", "not JSON", "[]", "{\"id\":\"private\"}" })
        {
            reply = invalid;
            await Invoke(HttpStatusCode.ServiceUnavailable, Preview, preview);
        }

        reply = JsonSerializer.Serialize(new { @sealed = Convert.ToBase64String(new byte[384]) });
        Assert.AreEqual(reply, await Invoke(HttpStatusCode.OK, Release, decision));
        after = () => advance(16);
        await Invoke(HttpStatusCode.ServiceUnavailable, Release, decision);
        await Invoke(HttpStatusCode.Forbidden, Release, decision);
        advance(0);
        after = null;
        reply = """{"sealed":"private"}""";
        await Invoke(HttpStatusCode.ServiceUnavailable, Release, decision);
        Assert.AreEqual(13, calls);
    }
}
