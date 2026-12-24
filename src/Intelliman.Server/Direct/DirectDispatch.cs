using System.Net;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Server.Preprocessing;
using Niobium.Messaging.Dapr;

namespace Intelliman.Server.Direct;

internal sealed class DispatchSubscription
{
    private readonly DaprQueue<DispatchPostCommand> queue;
    private readonly string publisher;
    private readonly string component;
    private readonly DaprPublisherSource? recoveryPublisher;
    private readonly DaprPublisherSource? preprocessPublisher;
    public string RoutingRevision { get; }

    public DispatchSubscription(IConfiguration root)
    {
        RoutingRevision = RelaySettings.RoutingRevision(root);
        queue = new(root["Dapr:PubSubName"] ?? "");
        publisher = SourceIdentity.RequireAlias(root["Dapr:PublisherAppId"] ?? "");
        component = root["Dapr:PublisherComponent"] ?? "";
        if (root.GetValue<bool>("Relay:PublicationRecovery:Enabled"))
        {
            // TEST deployment's own Dapr AppId/component are fixed and independent of Edge.
            string appId = root["Dapr:RecoveryPublisherAppId"] ?? "";
            string ownComponent = root["Dapr:PubSubName"] ?? "";
            if (appId != "intelliman-sender-test" || ownComponent != "intelliman-sender-test-bus"
                || publisher == appId || component == ownComponent)
                throw new InvalidOperationException("Configure the exact independent TEST recovery publisher.");
            recoveryPublisher = new(appId, ownComponent);
        }
        if(root.GetValue<bool>("Relay:PreprocessorDispatch:Enabled"))
        {
            if(recoveryPublisher is null || !DurableDispatchRegistration.Enabled(root)
                || root["Dapr:PreprocessorPublisherAppId"]!=PreprocessRegistration.AppId 
                || root["Dapr:PreprocessorPublisherComponent"]!=PreprocessRegistration.Component
                || publisher==PreprocessRegistration.AppId || component==PreprocessRegistration.Component)
                throw new InvalidOperationException("Configure the exact independent TEST Preprocessor publisher.");
            preprocessPublisher=new(PreprocessRegistration.AppId,PreprocessRegistration.Component);
        }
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
        if (recoveryPublisher is null)
            local.MapDaprQueue(queue, publisher, component);
        else if(preprocessPublisher is null)
            local.MapDaprQueue(queue, [new(publisher, component), recoveryPublisher]);
        else
            local.MapDaprQueue(queue, [new(publisher, component), recoveryPublisher,preprocessPublisher]);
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
            await flow.SendAsync(message, subscription.RoutingRevision, cancellationToken);
            logger.LogInformation("Sender accepted all requested operations for {Count} destinations.", message.Destinations.Count);
        }
        catch (Exception)
        {
            logger.LogError("Dispatcher stopped at {Stage}. Some operations may have succeeded.", flow.Stage);
            throw;
        }
    }
}
