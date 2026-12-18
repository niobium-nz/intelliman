using System.Net;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Niobium.Messaging.Dapr;

namespace Intelliman.Server.Direct;

internal sealed class DispatchSubscription
{
    private readonly DaprQueue<DispatchPostCommand> queue;
    private readonly string publisher;
    private readonly string component;
    public string Version { get; }

    public DispatchSubscription(IConfiguration root)
    {
        Version = SourceIdentity.RequireAlias(root["ConfigurationVersion"] ?? "");
        queue = new(root["Dapr:PubSubName"] ?? "");
        publisher = SourceIdentity.RequireAlias(root["Dapr:PublisherAppId"] ?? "");
        component = root["Dapr:PublisherComponent"] ?? "";
    }

    public void Map(WebApplication app)
    {
        // Loopback alone also matches a local proxy. Keep both subscription routes private.
        RouteGroupBuilder local = app.MapGroup("");
        local.AddEndpointFilter((context, next) =>
        {
            IHeaderDictionary headers = context.HttpContext.Request.Headers;
            if (headers.ContainsKey("Forwarded") || headers.ContainsKey("X-Forwarded-For"))
            {
                return ValueTask.FromResult<object?>(Results.StatusCode(StatusCodes.Status403Forbidden));
            }

            return next(context);
        });
        local.MapDaprQueue(queue, publisher, component);
    }
}

// WAHA itself never receives the operator or guard credentials. A plain WAHA
// listener cannot satisfy the supervisor contract, even with the same version.
internal sealed class GuardProof : DelegatingHandler
{
    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
    {
        HttpResponseMessage response;
        try
        {
            response = await base.SendAsync(request, token);
        }
        catch (HttpRequestException error) when (error.HttpRequestError == HttpRequestError.ConnectionError
            && request.Method == HttpMethod.Get && request.RequestUri?.AbsolutePath == "/api/sessions/default")
        {
            // A new replica may be waiting for the sidecar to start listening.
            return new HttpResponseMessage(HttpStatusCode.ServiceUnavailable);
        }

        bool owned = response.Headers.TryGetValues("X-Intelliman-Guard", out var proof)
            && proof.SequenceEqual(["owned-v1"]);
        if (response.IsSuccessStatusCode && !owned)
        {
            response.Dispose();
            throw new HttpRequestException("Sender ownership was not confirmed.");
        }

        return response;
    }
}

internal sealed class DirectDispatch(DispatchSubscription subscription, DispatchFlow flow, ILogger<DirectDispatch> logger)
    : IDaprQueueHandler<DispatchPostCommand>
{
    public async Task HandleAsync(DispatchPostCommand message, CancellationToken cancellationToken)
    {
        try
        {
            await flow.SendAsync(message, subscription.Version, cancellationToken);
            logger.LogInformation("Sender accepted all requested operations for {Count} destinations.", message.Destinations.Count);
        }
        catch (Exception)
        {
            logger.LogError("Dispatcher stopped at {Stage}. Some operations may have succeeded.", flow.Stage);
            throw;
        }
    }
}
