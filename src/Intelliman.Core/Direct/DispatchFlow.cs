using Intelliman.Contracts.Direct;
using Niobium.SNS;

namespace Intelliman.Core.Direct;

public enum DispatchStage
{
    Routing,
    Startup,
    Text,
    Media,
    Photo
}

// The owning host selects and proves the exact account independently of the
// neutral sending capability. Do not infer ownership from a destination address.
public enum DispatchRuntimeState { Working, Starting, Stopped, Unavailable, OperatorAttention }

public interface IDispatchSenderReadiness
{
    Task<DispatchRuntimeState> GetStateAsync(CancellationToken token);
    Task VerifyRuntimeAsync(CancellationToken token);
}

public sealed class DispatchFlow(SenderDestinations destinations, ImageReader images,
    ISocialSender sender, IDispatchSenderReadiness readiness, TimeProvider clock)
{
    public DispatchStage Stage { get; private set; }

    private static readonly TimeSpan Startup = TimeSpan.FromSeconds(30);

    public async Task SendAsync(DispatchPostCommand message, string configurationVersion, CancellationToken cancellationToken)
    {
        Stage = DispatchStage.Routing;
        cancellationToken.ThrowIfCancellationRequested();
        if (message.ConfigurationVersion != configurationVersion)
        {
            throw new InvalidOperationException("Configuration version mismatch.");
        }

        IReadOnlyList<string> groups = destinations.Resolve(message);
        await SendAuthorizedAsync(message.Post, groups, cancellationToken);
    }

    public async Task<int> SendNeutralAsync(SourcePostPublication publication, SenderOwnedRouting routing,
        CancellationToken cancellationToken)
    {
        Stage = DispatchStage.Routing;
        cancellationToken.ThrowIfCancellationRequested();
        IReadOnlyList<string> groups = routing.Resolve(publication);
        await SendAuthorizedAsync(publication.Post, groups, cancellationToken);
        return groups.Count;
    }

    public async Task<int> SendRetainedLegacyAsync(DispatchPostCommand command, LegacyDispatchBinding binding,
        CancellationToken cancellationToken)
    {
        Stage = DispatchStage.Routing;
        cancellationToken.ThrowIfCancellationRequested();
        IReadOnlyList<string> groups = binding.Resolve(command);
        await SendAuthorizedAsync(command.Post, groups, cancellationToken);
        return groups.Count;
    }

    // Only the sender's approved routing paths above supply complete selected
    // groups. Neutral messages cannot call this with a destination address.
    private async Task SendAuthorizedAsync(RelayPost post, IReadOnlyList<string> groups, CancellationToken cancellationToken)
    {
        SocialFeatures needed = post.Media.Count == 0 ? SocialFeatures.SendText : SocialFeatures.SendImage;
        if (sender.Channel != SocialChannel.WhatsApp || !sender.Features.HasFlag(needed))
            throw new InvalidOperationException("Selected sender does not support the requested operation.");
        Stage = DispatchStage.Startup;
        await WaitAsync(cancellationToken);
        foreach (string group in groups)
        {
            if (post.Media.Count == 0)
            {
                Stage = DispatchStage.Text;
                await RequireWorkingAsync(cancellationToken);
                await sender.SendTextAsync(new(SocialChannel.WhatsApp, group), post.Text, cancellationToken);
            }

            for (int i = 0; i < post.Media.Count; i++)
            {
                Stage = DispatchStage.Media;
                MediaReference reference = post.Media[i];
                byte[] bytes = await images.ReadAsync(reference, cancellationToken);
                SocialMediaContent image = new(reference.ContentType, bytes);
                Stage = DispatchStage.Photo;
                await RequireWorkingAsync(cancellationToken);
                await sender.SendImageAsync(new(SocialChannel.WhatsApp, group), image, i == 0 ? post.Text : "", cancellationToken);
            }
        }

        cancellationToken.ThrowIfCancellationRequested();
    }

    private async Task RequireWorkingAsync(CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        DispatchRuntimeState state = await readiness.GetStateAsync(token);
        if (state != DispatchRuntimeState.Working)
        {
            throw new InvalidOperationException("Sender is unavailable.");
        }
    }

    private async Task WaitAsync(CancellationToken token)
    {
        long start = clock.GetTimestamp();
        using CancellationTokenSource budget = new(Startup, clock);
        using CancellationTokenSource deadline = CancellationTokenSource.CreateLinkedTokenSource(token, budget.Token);
        while (true)
        {
            deadline.Token.ThrowIfCancellationRequested();
            DispatchRuntimeState state = await readiness.GetStateAsync(deadline.Token);
            if (state == DispatchRuntimeState.Working)
            {
                await readiness.VerifyRuntimeAsync(deadline.Token);
                deadline.Token.ThrowIfCancellationRequested();
                TimeSpan elapsed = clock.GetElapsedTime(start);
                if (elapsed >= Startup)
                {
                    throw new TimeoutException();
                }

                return;
            }

            if (state is not (DispatchRuntimeState.Starting or DispatchRuntimeState.Stopped or DispatchRuntimeState.Unavailable))
            {
                throw new InvalidOperationException("Sender needs operator attention.");
            }

            await Task.Delay(TimeSpan.FromMilliseconds(500), clock, deadline.Token);
        }
    }
}
