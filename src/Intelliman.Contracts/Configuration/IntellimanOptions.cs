namespace Intelliman.Contracts.Configuration;

public sealed class IntellimanOptions
{
    public const string SectionName = "Intelliman";

    public DeploymentEnvironment Environment { get; set; } = DeploymentEnvironment.Local;

    public HostRole Role { get; set; } = HostRole.Edge;

    public PipelineMode PipelineMode { get; set; } = PipelineMode.Direct;

    public WatcherOptions Watchers { get; set; } = new();
}