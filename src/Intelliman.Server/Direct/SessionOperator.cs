using System.Net;
using System.Security.Cryptography;
using System.Text;
using Intelliman.Contracts.Direct;
using Intelliman.Server.Onboarding;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Direct;

internal sealed class SessionOperator
{
    private readonly string alias;
    private readonly byte[] authorization;

    public SessionOperator(string account, string operatorKey)
    {
        alias = SourceIdentity.RequireAlias(account);
        if (alias is "." or ".." || !IsSecret(operatorKey))
        {
            throw new InvalidOperationException("Configure a private operator credential and account alias.");
        }

        authorization = Encoding.ASCII.GetBytes("Bearer " + operatorKey);
    }

    internal static bool IsSecret(string value)
        => value.Length is >= 32 and <= 128 && value.All(c => c is >= '!' and <= '~');

    // Compare only against the already admitted private role credential; never expose or replace it.
    internal bool MatchesOwner(string account, string key) => alias == account && IsSecret(key)
        && CryptographicOperations.FixedTimeEquals(authorization, Encoding.ASCII.GetBytes("Bearer " + key));

    public void Map(WebApplication app)
    {
        foreach (string operation in new[] { "status", "qr" })
        {
            app.MapGet($"/operator/whatsapp/{alias}/{operation}", (HttpContext context, IWahaSession session,
                CancellationToken token) => ObserveAsync(context, session, operation, token));
        }

        if (app.Services.GetService<LegacyGroupManager>() is LegacyGroupManager catalog)
        {
            string path = $"/operator/whatsapp/{alias}/legacy-catalog/groups";
            app.MapGet(path, (HttpContext context, CancellationToken token) =>
                ManageLegacyAsync(context, async () => Results.Json(await catalog.InventoryAsync(token)), token));
            app.MapPost(path, (HttpContext context, CancellationToken token) =>
                ManageLegacyAsync(context, async () =>
                {
                    Dictionary<string, string> body = await OnboardingEndpoint.BodyAsync(context.Request, ["alias", "choice"], token);
                    return Results.Json(await catalog.AddAsync(body["alias"], body["choice"], token));
                }, token));
        }
    }

    private bool HasCredential(HttpContext context) => CryptographicOperations.FixedTimeEquals(authorization,
        Encoding.UTF8.GetBytes(context.Request.Headers.Authorization.ToString()));

    private bool Authorized(HttpContext context) => PrivatePeer(context) && HasCredential(context);

    private async Task<IResult> ManageLegacyAsync(HttpContext context, Func<Task<IResult>> run, CancellationToken token)
    {
        if (!PrivateLoopbackAuthority(context) || !HasCredential(context))
        {
            return Results.NotFound();
        }

        try
        {
            return await run();
        }
        catch (OnboardingException error)
        {
            return OnboardingEndpoint.Problem(error);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        {
            return Results.StatusCode(503);
        }
    }

    internal static bool PrivatePeer(HttpContext context)
    {
        context.Response.Headers.CacheControl = "private, no-store";
        context.Response.Headers.Pragma = "no-cache";
        context.Response.Headers.XContentTypeOptions = "nosniff";
        return context.Connection.RemoteIpAddress is IPAddress peer && IPAddress.IsLoopback(peer)
            && !context.Request.QueryString.HasValue
            && !context.Request.Headers.ContainsKey("Forwarded")
            && !context.Request.Headers.ContainsKey("X-Forwarded-For");
    }

    // The private recovery/dashboard surfaces additionally bind the exact
    // loopback request authority; the general sender/onboarding peer contract
    // is intentionally unchanged.
    internal static bool PrivateLoopbackAuthority(HttpContext context) => PrivatePeer(context)
        && !context.Request.Headers.ContainsKey("X-Forwarded-Host")
        && (context.Request.Host.Host is "localhost" or "127.0.0.1" or "[::1]");

    private async Task<IResult> ObserveAsync(HttpContext context, IWahaSession session, string operation, CancellationToken token)
    {
        if (!Authorized(context))
        {
            return Results.NotFound();
        }

        try
        {
            await session.VerifyRuntimeAsync(token);
            if (operation == "qr")
            {
                byte[] png = await session.GetQrPngAsync(token);
                return Results.Bytes(png, "image/png");
            }

            WahaSessionState state = await session.GetStatusAsync(token);
            return Results.Ok(new { Status = state.ToString() });
        }
        catch (WahaException)
        {
            return Results.StatusCode(StatusCodes.Status503ServiceUnavailable);
        }
    }
}
