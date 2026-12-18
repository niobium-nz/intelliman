using System.Net;
using System.Security.Cryptography;
using System.Text;
using Intelliman.Contracts.Direct;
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

    public void Map(WebApplication app)
    {
        foreach (string operation in new[] { "status", "qr" })
        {
            app.MapGet($"/operator/whatsapp/{alias}/{operation}", (HttpContext context, IWahaSession session,
                CancellationToken token) => ObserveAsync(context, session, operation, token));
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

    private async Task<IResult> ObserveAsync(HttpContext context, IWahaSession session, string operation, CancellationToken token)
    {
        bool local = PrivatePeer(context);
        if (!local || !CryptographicOperations.FixedTimeEquals(authorization,
            Encoding.UTF8.GetBytes(context.Request.Headers.Authorization.ToString())))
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
