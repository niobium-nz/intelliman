using Intelliman.Contracts.Direct;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Core.Direct;

public enum DispatchStage
{
    Routing,
    Startup,
    Text,
    Media,
    Photo
}

public sealed class DispatchFlow(SenderDestinations destinations, ImageReader images, IWahaSender sender, TimeProvider clock)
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
        Stage = DispatchStage.Startup;
        await WaitAsync(cancellationToken);
        foreach (string group in groups)
        {
            if (message.Post.Media.Count == 0)
            {
                Stage = DispatchStage.Text;
                await RequireWorkingAsync(cancellationToken);
                await sender.SendTextAsync(group, message.Post.Text, cancellationToken);
            }

            for (int i = 0; i < message.Post.Media.Count; i++)
            {
                Stage = DispatchStage.Media;
                MediaReference reference = message.Post.Media[i];
                byte[] bytes = await images.ReadAsync(reference, cancellationToken);
                WahaImage image = new(reference.ContentType, bytes);
                Stage = DispatchStage.Photo;
                await RequireWorkingAsync(cancellationToken);
                await sender.SendImageAsync(group, image, i == 0 ? message.Post.Text : "", cancellationToken);
            }
        }

        cancellationToken.ThrowIfCancellationRequested();
    }

    private async Task RequireWorkingAsync(CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        WahaSessionState state = await sender.GetStatusAsync(token);
        if (state != WahaSessionState.Working)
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
            WahaSessionState state = await sender.GetStatusAsync(deadline.Token);
            if (state == WahaSessionState.Working)
            {
                await sender.VerifyRuntimeAsync(deadline.Token);
                deadline.Token.ThrowIfCancellationRequested();
                TimeSpan elapsed = clock.GetElapsedTime(start);
                if (elapsed >= Startup)
                {
                    throw new TimeoutException();
                }

                return;
            }

            if (state is not (WahaSessionState.Starting or WahaSessionState.Stopped or WahaSessionState.Unavailable))
            {
                throw new InvalidOperationException("Sender needs operator attention.");
            }

            await Task.Delay(TimeSpan.FromMilliseconds(500), clock, deadline.Token);
        }
    }
}
