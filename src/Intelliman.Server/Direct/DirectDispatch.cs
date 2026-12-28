using System.Net;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Server.Preprocessing;
using Niobium.Messaging;
using Niobium.Messaging.Dapr;

namespace Intelliman.Server.Direct;

internal sealed class DispatchSubscription
{
    private readonly DaprQueue<DispatchPostCommand>? queue;
    private readonly DaprQueue<RelayQueueEnvelope>? independentQueue;
    private readonly string? routingRevision;
    private readonly string publisher;
    private readonly string component;
    private readonly DaprPublisherSource? recoveryPublisher;
    private readonly string? verifiedRecoveryApp;
    private readonly string? verifiedRecoveryComponent;
    private readonly DaprPublisherSource? preprocessPublisher;
    private readonly string? verifiedPreprocessApp;
    private readonly string? verifiedPreprocessComponent;
    public string RoutingRevision => routingRevision ?? throw new InvalidOperationException("No legacy routing revision for the independent queue.");

    public DispatchSubscription(IConfiguration root, string? nativeAppName)
    {
        if (IndependentQueueSettings.Enabled(root))
        {
            if (root.GetValue<bool>("Relay:PublicationRecovery:Enabled") || root.GetValue<bool>("Relay:PreprocessorDispatch:Enabled")
                || DurableDispatchRegistration.Enabled(root))
                throw new InvalidOperationException("Independent queue does not enable legacy recovery publishers.");
            independentQueue = new(root["Dapr:PubSubName"] ?? "", IndependentQueueSettings.QueueName);
        }
        else
        {
            routingRevision = RelaySettings.RoutingRevision(root);
            queue = new(root["Dapr:PubSubName"] ?? "");
        }
        publisher = SourceIdentity.RequireAlias(root["Dapr:PublisherAppId"] ?? "");
        component = root["Dapr:PublisherComponent"] ?? "";
        if (root.GetValue<bool>("Relay:PublicationRecovery:Enabled"))
        {
            // The generated ACA model uses the same app name for Dapr's
            // local AppId and the recovery publisher. Verify it against the
            // platform's current app name, not an environment-name constant.
            // The Dapr component remains scoped by the deployed host model;
            // this is not authorization to publish from a different role.
            string appId = SourceIdentity.RequireAlias(root["Dapr:RecoveryPublisherAppId"] ?? "");
            string ownComponent = root["Dapr:PubSubName"] ?? "";
            if (string.IsNullOrWhiteSpace(nativeAppName) || appId != nativeAppName
                || publisher == appId || component == ownComponent)
                throw new InvalidOperationException("Configure the exact independent owning recovery publisher.");
            recoveryPublisher = new(appId, ownComponent);
            verifiedRecoveryApp = appId;
            verifiedRecoveryComponent = ownComponent;
        }
        if(root.GetValue<bool>("Relay:PreprocessorDispatch:Enabled"))
        {
            if(recoveryPublisher is null || !DurableDispatchRegistration.Enabled(root))
                throw new InvalidOperationException("Preprocessor dispatch requires independently configured durable recovery.");
            var preprocess=PreprocessorAuthority.Require(root["Dapr:PreprocessorPublisherAppId"],root["Dapr:PreprocessorPublisherComponent"]);
            preprocess.RequireIndependent(publisher,component);
            preprocess.RequireIndependent(root["Dapr:RecoveryPublisherAppId"],root["Dapr:PubSubName"]);
            preprocessPublisher=new(preprocess.AppId,preprocess.Component);
            verifiedPreprocessApp=preprocess.AppId;
            verifiedPreprocessComponent=preprocess.Component;
        }
    }

    // This instance qualified the actual native recovery app in its constructor.
    // Reuse that exact configured publisher/receiver contract when composing
    // the private recovery operator; a different configuration cannot borrow it.
    internal bool MatchesVerifiedRecoveryOwner(IConfiguration root)
        => verifiedRecoveryApp is not null
            && verifiedRecoveryApp == root["Dapr:RecoveryPublisherAppId"]
            && verifiedRecoveryComponent == root["Dapr:PubSubName"]
            && publisher == root["Dapr:PublisherAppId"]
            && component == root["Dapr:PublisherComponent"]
            && RoutingRevision == RelaySettings.RoutingRevision(root)
            && root.GetValue<bool>("Relay:PreprocessorDispatch:Enabled") == (preprocessPublisher is not null)
            && (preprocessPublisher is null || verifiedPreprocessApp == root["Dapr:PreprocessorPublisherAppId"]
                && verifiedPreprocessComponent == root["Dapr:PreprocessorPublisherComponent"]);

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
        if (independentQueue is not null)
        {
            local.MapDaprQueue(independentQueue, publisher, component);
            return;
        }
        if (recoveryPublisher is null)
            local.MapDaprQueue(queue!, publisher, component);
        else if(preprocessPublisher is null)
            local.MapDaprQueue(queue!, [new(publisher, component), recoveryPublisher]);
        else
            local.MapDaprQueue(queue!, [new(publisher, component), recoveryPublisher,preprocessPublisher]);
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
    : IMessageHandler<DispatchPostCommand>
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

internal sealed class IndependentDispatch(DispatchFlow flow, SenderOwnedRouting routing,
    ILogger<IndependentDispatch> logger, LegacyDispatchBinding? retained = null) : IMessageHandler<RelayQueueEnvelope>
{
    public async Task HandleAsync(RelayQueueEnvelope message, CancellationToken cancellationToken)
    {
        try
        {
            int count = message.Neutral is { } publication
                ? await flow.SendNeutralAsync(publication, routing, cancellationToken)
                : message.Legacy is { } legacy && retained is not null
                    ? await flow.SendRetainedLegacyAsync(legacy, retained, cancellationToken)
                    : throw new InvalidOperationException("No retained binding for this legacy queue message.");
            logger.LogInformation("Sender accepted all requested operations for {Count} destinations.", count);
        }
        catch (Exception)
        {
            logger.LogError("Dispatcher stopped at {Stage}. Some operations may have succeeded.", flow.Stage);
            throw;
        }
    }
}
