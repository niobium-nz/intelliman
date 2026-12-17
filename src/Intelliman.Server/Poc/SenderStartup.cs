using System.Text.Json;

namespace Intelliman.Server.Poc;

// IM-102/103. Bound the initial wait in one callback. Never request a QR.
internal static class SenderStartup
{
    private static readonly TimeSpan Budget = TimeSpan.FromSeconds(30);
    private static readonly TimeSpan Interval = TimeSpan.FromMilliseconds(500);

    internal static async Task<bool> WaitAsync(HttpClient client, string key, TimeProvider clock, ILogger logger,
        CancellationToken token, bool direct = false)
    {
        long start = clock.GetTimestamp();
        using CancellationTokenSource limit = new(Budget, clock);
        using CancellationTokenSource deadline = CancellationTokenSource.CreateLinkedTokenSource(token, limit.Token);
        string outcome;
        try
        {
            outcome = await ObserveAsync(client, key, clock, deadline.Token);
        }
        catch (OperationCanceledException) when (deadline.IsCancellationRequested)
        {
            outcome = "timeout";
        }
        catch (Exception error) when (error is HttpRequestException or JsonException)
        {
            outcome = "invalid-response";
        }

        // Also reject a late WORKING response if timer delivery itself was delayed.
        TimeSpan elapsed = clock.GetElapsedTime(start);
        if (token.IsCancellationRequested)
        {
            outcome = "cancelled";
        }
        else if (deadline.IsCancellationRequested || elapsed >= Budget)
        {
            outcome = "timeout";
        }

        logger.LogInformation("F05 {Trial} startup {Outcome} after {ElapsedMs} ms", direct ? "Direct" : "no-send", outcome,
            (long)elapsed.TotalMilliseconds);
        return outcome == "WORKING";
    }

    private static async Task<string> ObserveAsync(HttpClient client, string key, TimeProvider clock, CancellationToken token)
    {
        while (true)
        {
            token.ThrowIfCancellationRequested();
            try
            {
                string? status = await OperatorProbe.ReadStatusAsync(client, key, token);
                if (status is "WORKING" or "FAILED" or "SCAN_QR_CODE")
                {
                    return status;
                }
            }
            catch (HttpRequestException error) when (error.HttpRequestError == HttpRequestError.ConnectionError)
            {
                // The sidecar may still be waiting for ownership before opening its listener.
            }
            catch (OperationCanceledException) when (!token.IsCancellationRequested)
            {
                // One local HTTP read timed out. The original callback deadline still applies.
            }

            await Task.Delay(Interval, clock, token);
        }
    }
}