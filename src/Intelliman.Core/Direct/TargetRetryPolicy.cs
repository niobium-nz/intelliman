namespace Intelliman.Core.Direct;

// Immutable ordinary per-operation policy, persisted with each target. Keeping
// the maximum backoff within five minutes leaves the existing six-minute
// claim/reconciliation window strictly stronger for uncertain submissions.
public sealed record TargetRetryPolicy
{
    public const int DefaultAttemptLimit = 3;
    public const int MaximumConfiguredAttempts = 10;
    public const int MaximumConfiguredBackoffSeconds = 300;
    public static TargetRetryPolicy Default { get; } = new(DefaultAttemptLimit, 30, MaximumConfiguredBackoffSeconds);

    public TargetRetryPolicy(int attemptLimit, int initialBackoffSeconds, int maximumBackoffSeconds)
    {
        if (attemptLimit is < 1 or > MaximumConfiguredAttempts
            || initialBackoffSeconds is < 1 or > MaximumConfiguredBackoffSeconds
            || maximumBackoffSeconds < initialBackoffSeconds || maximumBackoffSeconds > MaximumConfiguredBackoffSeconds)
            throw new ArgumentOutOfRangeException(nameof(attemptLimit), "Invalid bounded target retry policy.");
        AttemptLimit = attemptLimit;
        InitialBackoffSeconds = initialBackoffSeconds;
        MaximumBackoffSeconds = maximumBackoffSeconds;
    }

    public int AttemptLimit { get; }
    public int InitialBackoffSeconds { get; }
    public int MaximumBackoffSeconds { get; }

    public TimeSpan Delay(int attempted)
    {
        if (attempted < 1)
            throw new ArgumentOutOfRangeException(nameof(attempted));
        long seconds = Math.Min(MaximumBackoffSeconds, (long)InitialBackoffSeconds << Math.Min(attempted - 1, 16));
        return TimeSpan.FromSeconds(seconds);
    }
}
