using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Preprocessing;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.Messaging;
using Niobium.Platform;
using Niobium.SNS;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Direct;

// The fingerprint is the same private, owner-selected account binding that
// configures the named-session supervisor. Successful replies from an old or
// differently configured supervisor cannot authorize this durable transport.
internal sealed class CatalogAccountProof(string fingerprint) : DelegatingHandler
{
    internal static string RequireFingerprint(string? value)
        => value is { Length: 64 } && value.All(char.IsAsciiHexDigitLower)
            ? value : throw new InvalidOperationException("Named sender binding is required.");

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
    {
        HttpResponseMessage response = await base.SendAsync(request, token);
        if (response.IsSuccessStatusCode && (!response.Headers.TryGetValues("X-Intelliman-Catalog-Account", out var proof)
            || !proof.SequenceEqual([RequireFingerprint(fingerprint)])))
        {
            response.Dispose();
            throw new HttpRequestException("Selected sender binding was not verified.");
        }
        return response;
    }
}

internal sealed class CatalogDispatchBindings(EdgeRoutes routes, SenderDestinations destinations,
    string fingerprint, IWahaReceiptSender sender, TimeProvider clock, PreprocessDispatchCustody? custody = null) : IDispatchBindingResolver
{
    // This is immutable configured account/group addressing from the private
    // owner route projection. Never take a physical group from the queue.
    internal (VerifiedDispatchRoute Route, IReadOnlyList<string> Addresses) ResolveConfigured(DispatchPostCommand command)
    {
        if (!routes.Admits(command))
            throw new InvalidOperationException("Frozen route is not current.");
        IReadOnlyList<string> groups = destinations.Resolve(command);
        var proof = CatalogAccountProof.RequireFingerprint(fingerprint);
        return (new(command.ConfigurationVersion, command.RouteId, command.Post.Source,
            [.. command.Destinations.Select((d, i) => new VerifiedDispatchBinding(destinations.AccountAlias,
                d.DestinationId, BindingDigest(destinations.AccountAlias, d.DestinationId, groups[i], proof), true))]), groups);
    }

    internal static string BindingDigest(string account, string alias, string address, string fingerprint)
        => Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(
            new { Schema = 1, Account = account, Alias = alias, Address = address, Fingerprint = fingerprint })));

    public async Task<VerifiedDispatchRoute> ResolveAsync(DispatchPostCommand command, CancellationToken token)
    {
        await VerifyCustodyAsync(command,token);
        var configured = ResolveConfigured(command);
        // Retry only readiness reads. A named supervisor's Working response
        // entails selectedVendor's fresh provider identity check plus mount proof.
        using var budget = new CancellationTokenSource(TimeSpan.FromSeconds(75), clock);
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(token, budget.Token);
        while (true)
        {
            linked.Token.ThrowIfCancellationRequested();
            var status = await sender.GetStatusAsync(linked.Token);
            if (status == WahaSessionState.Working)
            {
                await sender.VerifyRuntimeAsync(linked.Token);
                linked.Token.ThrowIfCancellationRequested();
                return configured.Route;
            }
            if (status is not (WahaSessionState.Starting or WahaSessionState.Stopped or WahaSessionState.Unavailable))
                throw new InvalidOperationException("Selected sender requires operator attention.");
            await Task.Delay(TimeSpan.FromMilliseconds(500), clock, linked.Token);
        }
    }

    internal Task VerifyCustodyAsync(DispatchPostCommand command,CancellationToken token)
        =>custody?.VerifyAsync(command,token)??Task.CompletedTask;

    internal async Task VerifyWorkingAsync(CancellationToken token)
    {
        if (await sender.GetStatusAsync(token) != WahaSessionState.Working)
            throw new InvalidOperationException("Selected sender is not working.");
        await sender.VerifyRuntimeAsync(token);
    }
}

// Exactly one physical API call after validating the frozen target and media.
// The actual Niobium receipt methods validate provider group + self + message key.
internal sealed class WahaDurableDispatchTransport(CatalogDispatchBindings bindings,
    ImageReader images, ISocialSender sender, TimeProvider clock) : IDurableDispatchTransport
{
    public async Task<DispatchSubmissionResult> SubmitAsync(DispatchSubmissionRequest request, CancellationToken token)
    {
        bool submitted = false;
        void CheckDeadline()
        {
            token.ThrowIfCancellationRequested();
            if (clock.GetUtcNow() >= request.SubmitDeadline)
                throw new TimeoutException("Durable operation deadline expired.");
        }
        try
        {
            CheckDeadline();
            await bindings.VerifyCustodyAsync(request.Command,token);
            var binding = bindings.ResolveConfigured(request.Command);
            int selected = -1;
            for (int i = 0; i < binding.Route.Bindings.Length; i++)
            {
                VerifiedDispatchBinding item = binding.Route.Bindings[i];
                FrozenTarget candidate = TargetDeliveryLedger.Freeze(request.Command,
                    request.Command.Destinations[i], item.AccountAlias, item.BindingSha256);
                if (candidate.TargetKey != request.Target.TargetKey)
                    continue;
                TargetDeliveryLedger.RequireSameSnapshot(TargetDeliveryLedger.Initial(candidate), request.Target);
                selected = i;
                break;
            }
            if (selected < 0 || request.OperationIndex < 0 || request.OperationIndex >= request.Target.Operations.Length
                || string.IsNullOrWhiteSpace(request.ClaimId))
                throw new InvalidOperationException("Durable target or claim differs.");

            string group = binding.Addresses[selected];
            TargetOperation operation = request.Target.Operations[request.OperationIndex];
            // Fetch and verify exact frozen content before any provider send.
            SocialMediaContent? image = null;
            SocialFeatures needed = operation.Kind == TargetOperationKind.Image ? SocialFeatures.SendImage : SocialFeatures.SendText;
            if (sender.Channel != SocialChannel.WhatsApp || !sender.Features.HasFlag(needed))
                throw new InvalidOperationException("Selected sender cannot submit the frozen operation.");
            if (operation.Kind == TargetOperationKind.Image)
            {
                MediaReference reference = request.Command.Post.Media[request.OperationIndex];
                image = new(reference.ContentType, await images.ReadAsync(reference, token));
            }
            CheckDeadline();
            await bindings.VerifyWorkingAsync(token);
            CheckDeadline();

            // After invoking the sender, even a synchronous exception or lost
            // response is uncertain, never “proven before submission”.
            submitted = true;
            SocialEndpoint destination = new(SocialChannel.WhatsApp, group);
            SocialSendReceipt result = image is null
                ? await sender.SendTextAsync(destination, request.Command.Post.Text, token)
                : await sender.SendImageAsync(destination, image, request.OperationIndex == 0 ? request.Command.Post.Text : "", token);
            return new(DispatchSubmissionOutcome.ProviderAccepted, request.Target.BindingSha256,
                result.ProviderIdentitySha256);
        }
        catch (Exception)
        {
            return new(submitted ? DispatchSubmissionOutcome.Unknown : DispatchSubmissionOutcome.ProvenBeforeSubmitFailure);
        }
    }
}

internal sealed class DurableQueueDispatch(DurableDispatchCoordinator coordinator, ILogger<DurableQueueDispatch> logger)
    : IMessageHandler<DispatchPostCommand>
{
    public async Task HandleAsync(DispatchPostCommand message, CancellationToken cancellationToken)
    {
        var result = await coordinator.RunAsync(message, cancellationToken);
        if (!result.AllProviderAccepted)
        {
            logger.LogWarning("Durable dispatch has {Count} unfinished targets; persisted recovery will continue.",
                result.Targets.Count(t => t.Outcome != DurableDispatchOutcome.ProviderAccepted));
            // Dapr must not report success until all requested operations have
            // accepted provider evidence. Recovery owns the same durable state.
            throw new InvalidOperationException("Durable dispatch has unfinished operations.");
        }
        logger.LogInformation("Durable sender has provider evidence for {Count} targets.", result.Targets.Length);
    }
}

internal static class DurableDispatchRegistration
{
    internal static bool Enabled(IConfiguration root) => root.GetValue<bool>("Relay:DurableDispatch:Enabled");

    internal static void AddDurableDispatchRuntime(this IServiceCollection services, IConfiguration root, string fingerprint, string? guardKey=null)
    {
        if (!root.GetValue<bool>("Relay:PublicationRecovery:Enabled")
            || !root.GetValue<bool>("Dispatch:Enabled") || root["Environment"]?.ToUpperInvariant() is not ("TEST" or "PROD")
            || root.GetValue<bool>("WhatsApp:LegacyCatalog:Enabled"))
            throw new InvalidOperationException("Durable dispatch requires configured hosted recovery and named sender.");
        fingerprint = CatalogAccountProof.RequireFingerprint(fingerprint);
        // New targets freeze this bounded configuration; existing target
        // snapshots remain authoritative across configuration changes.
        services.AddSingleton(new TargetRetryPolicy(
            root.GetValue<int>("Relay:DurableDispatch:MaximumAttemptsPerOperation", TargetRetryPolicy.Default.AttemptLimit),
            root.GetValue<int>("Relay:DurableDispatch:InitialRetryBackoffSeconds", TargetRetryPolicy.Default.InitialBackoffSeconds),
            root.GetValue<int>("Relay:DurableDispatch:MaximumRetryBackoffSeconds", TargetRetryPolicy.Default.MaximumBackoffSeconds)));
        services.AddRepository<DispatchTargetManifest>(TargetDeliveryRecord.Table);
        services.AddRepository<TargetDeliveryRecord>(TargetDeliveryRecord.Table);
        services.AddRepository<TargetRecoveryCursor>(TargetDeliveryRecord.Table);
        services.AddRepository<AcknowledgedPublicationCursor>(PublicationIntent.Table);
        services.AddTransient<ITargetDeliveryStore, TableTargetDeliveryStore>();
        services.AddTransient<ITargetRecoveryScan, TableTargetRecoveryScan>();
        services.AddTransient<IAcknowledgedPublicationScan, TableAcknowledgedPublicationScan>();
        bool targetHistory=root.GetValue<bool>("Relay:HistoryRecovery:TargetEnabled");
#if INTELLIMAN_WAHA_HISTORY
        if(targetHistory)
        {
            var groups=root.GetSection("Destinations").GetChildren()
                .ToDictionary(d=>d.Key,d=>d["GroupId"]??"",StringComparer.Ordinal);
            GuardedWahaTargetHistoryClient.Register(services,guardKey??"",root["WhatsApp:AccountAlias"]??"",fingerprint,groups);
        }
        else
#else
        if(targetHistory)throw new InvalidOperationException("Target history requires the independently verified optional build.");
#endif
        services.AddTransient<ITargetHistory, UnavailableWahaTargetHistory>();
        services.AddScoped(sp => new CatalogDispatchBindings(sp.GetRequiredService<EdgeRoutes>(),
            sp.GetRequiredService<SenderDestinations>(), fingerprint,
            sp.GetRequiredService<IWahaReceiptSender>(), sp.GetRequiredService<TimeProvider>(),
            sp.GetService<PreprocessDispatchCustody>()));
        services.AddScoped<IDispatchBindingResolver>(sp => sp.GetRequiredService<CatalogDispatchBindings>());
        services.AddScoped<IDurableDispatchTransport, WahaDurableDispatchTransport>();
        services.AddScoped<DurableDispatchCoordinator>();
        services.AddScoped<TargetRecovery>();
        services.AddScoped<AcknowledgedPublicationRecovery>();
        services.AddScoped<IMessageHandler<DispatchPostCommand>, DurableQueueDispatch>();
        services.AddHostedService<DurableTargetRecoveryHostedService>();
    }
}
