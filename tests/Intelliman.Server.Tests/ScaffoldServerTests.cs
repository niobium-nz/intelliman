using System.Net;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Diagnostics.HealthChecks;
using Microsoft.VisualStudio.TestTools.UnitTesting;

[assembly: Parallelize(Scope = ExecutionScope.MethodLevel)]

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class ScaffoldServerTests
{
    [TestMethod]
    [DataRow("Edge", "Staging", "TEST")]
    [DataRow("Dispatcher", "Production", "PROD")]
    [DataRow("Preprocessor", "Production", "PROD")]
    public async Task EveryRoleExposesProbesButNotDevelopmentDiagnosticsOutsideDevelopment(
        string role, string hostEnvironment, string deploymentEnvironment)
    {
        Dictionary<string, string?> settings = CreateSettings(role, deploymentEnvironment);
        await using ScaffoldServerFactory factory = new(hostEnvironment, settings);
        using HttpClient client = factory.CreateClient();

        foreach (string path in new[] { "/health", "/alive" })
        {
            using HttpResponseMessage response = await client.GetAsync(path);
            Assert.AreEqual(HttpStatusCode.OK, response.StatusCode, $"{role} {path}");
            Assert.AreEqual("Healthy", await response.Content.ReadAsStringAsync());
        }

        using HttpResponseMessage diagnosticResponse = await client.GetAsync("/scaffold");
        Assert.AreEqual(HttpStatusCode.NotFound, diagnosticResponse.StatusCode);
    }

    [TestMethod]
    [DataRow(HealthStatus.Degraded, false, HttpStatusCode.OK)]
    [DataRow(HealthStatus.Unhealthy, false, HttpStatusCode.OK)]
    [DataRow(HealthStatus.Unhealthy, true, HttpStatusCode.ServiceUnavailable)]
    public async Task ReadinessIncludesAllChecksAndLivenessOnlyIncludesLiveChecks(
        HealthStatus status, bool live, HttpStatusCode expectedLiveness)
    {
        await using ScaffoldServerFactory factory = new("Production", CreateSettings("Dispatcher", "TEST"));
        await using WebApplicationFactory<global::Program> host = factory.WithWebHostBuilder(builder =>
            builder.ConfigureServices(services => services.AddHealthChecks()
                .AddCheck("test-dependency", () => new HealthCheckResult(status, "private details"),
                    tags: live ? ["live"] : [])));
        using HttpClient client = host.CreateClient();

        using HttpResponseMessage readiness = await client.GetAsync("/health");
        using HttpResponseMessage liveness = await client.GetAsync("/alive");

        Assert.AreEqual(HttpStatusCode.ServiceUnavailable, readiness.StatusCode);
        Assert.AreEqual(status.ToString(), await readiness.Content.ReadAsStringAsync());
        Assert.AreEqual(expectedLiveness, liveness.StatusCode);
        Assert.AreEqual(live ? status.ToString() : "Healthy", await liveness.Content.ReadAsStringAsync());
    }

    [TestMethod]
    [DataRow("Edge", true)]
    [DataRow("Dispatcher", false)]
    [DataRow("Preprocessor", false)]
    public async Task DevelopmentDiagnosticsDescribeConfigurationWithoutClaimingActiveIntegrations(
        string role, bool expectedFacebookWatcher)
    {
        const string fabricatedSecret = "TEST-ONLY-DO-NOT-LEAK-09417";
        Dictionary<string, string?> settings = CreateSettings(role, "TEST");
        settings["Intelliman:Watchers:FacebookPage:Enabled"] = "true";
        settings["Intelliman:Watchers:FacebookPage:ApiKey"] = fabricatedSecret;
        settings["Intelliman:Dispatcher:WhatsApp:ApiKey"] = fabricatedSecret;
        settings["ConnectionStrings:Storage"] = fabricatedSecret;
        await using ScaffoldServerFactory factory = new("Development", settings);
        using HttpClient client = factory.CreateClient();

        using HttpResponseMessage response = await client.GetAsync("/scaffold");
        Assert.AreEqual(HttpStatusCode.OK, response.StatusCode);
        string responseText = await response.Content.ReadAsStringAsync();
        using JsonDocument document = JsonDocument.Parse(responseText);
        JsonElement root = document.RootElement;

        Assert.AreEqual("intelliman", root.GetProperty("service").GetString());
        Assert.AreEqual("Scaffold", root.GetProperty("stage").GetString());
        Assert.AreEqual(role, root.GetProperty("role").GetString());
        Assert.AreEqual("TEST", root.GetProperty("environment").GetString());
        Assert.AreEqual("Direct", root.GetProperty("pipelineMode").GetString());
        Assert.AreEqual(0, root.GetProperty("activeIntegrations").GetArrayLength());
        JsonElement watchers = root.GetProperty("configuredWatchers");
        Assert.AreEqual(expectedFacebookWatcher, watchers.GetProperty("facebookPage").GetBoolean());
        Assert.IsFalse(watchers.GetProperty("whatsApp").GetBoolean());
        Assert.IsFalse(responseText.Contains(fabricatedSecret, StringComparison.Ordinal));
        Assert.IsFalse(responseText.Contains("ApiKey", StringComparison.OrdinalIgnoreCase));
        Assert.IsFalse(responseText.Contains("ConnectionStrings", StringComparison.OrdinalIgnoreCase));
    }

    [TestMethod]
    public async Task FacebookOnlyEdgeStartsWithoutWhatsAppOrProviderCredentials()
    {
        Dictionary<string, string?> settings = CreateSettings("Edge", "LOCAL");
        settings["Intelliman:Watchers:FacebookPage:Enabled"] = "true";
        await using ScaffoldServerFactory factory = new("Development", settings);
        using HttpClient client = factory.CreateClient();

        using HttpResponseMessage response = await client.GetAsync("/scaffold");
        response.EnsureSuccessStatusCode();
        using JsonDocument document = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        JsonElement root = document.RootElement;

        Assert.AreEqual("LOCAL", root.GetProperty("environment").GetString());
        Assert.IsTrue(root.GetProperty("configuredWatchers").GetProperty("facebookPage").GetBoolean());
        Assert.IsFalse(root.GetProperty("configuredWatchers").GetProperty("whatsApp").GetBoolean());
        Assert.AreEqual(0, root.GetProperty("activeIntegrations").GetArrayLength());
    }

    [TestMethod]
    [DataRow("99", "99")]
    [DataRow("ManagedPage", "AllPosts")]
    public async Task DisabledWatchersNeedNoCredentialsAndIgnoreIrrelevantScopeValues(string accessMode, string contentScope)
    {
        Dictionary<string, string?> settings = CreateSettings("Edge", "TEST");
        settings["Intelliman:Watchers:FacebookPage:Enabled"] = "false";
        settings["Intelliman:Watchers:FacebookPage:AccessMode"] = accessMode;
        settings["Intelliman:Watchers:FacebookPage:ContentScope"] = contentScope;
        await using ScaffoldServerFactory factory = new("Production", settings);
        using HttpClient client = factory.CreateClient();

        using HttpResponseMessage response = await client.GetAsync("/health");

        Assert.AreEqual(HttpStatusCode.OK, response.StatusCode);
    }

    [TestMethod]
    [DataRow("Dispatcher", "true", "99")]
    [DataRow("Preprocessor", "true", "99")]
    [DataRow("Dispatcher", "malformed-boolean", "ManagedPage")]
    [DataRow("Preprocessor", "malformed-boolean", "ManagedPage")]
    public async Task CloudRolesDoNotStartOrValidateEdgeWatchers(string role, string enabled, string invalidScope)
    {
        Dictionary<string, string?> settings = CreateSettings(role, "TEST");
        settings["Intelliman:Watchers:WhatsApp:Enabled"] = enabled;
        settings["Intelliman:Watchers:FacebookPage:Enabled"] = enabled;
        settings["Intelliman:Watchers:FacebookPage:AccessMode"] = invalidScope;
        settings["Intelliman:Watchers:FacebookPage:ContentScope"] = invalidScope;
        await using ScaffoldServerFactory factory = new("Development", settings);
        using HttpClient client = factory.CreateClient();

        using HttpResponseMessage response = await client.GetAsync("/scaffold");
        response.EnsureSuccessStatusCode();
        using JsonDocument document = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        JsonElement root = document.RootElement;

        Assert.IsFalse(root.GetProperty("configuredWatchers").GetProperty("whatsApp").GetBoolean());
        Assert.IsFalse(root.GetProperty("configuredWatchers").GetProperty("facebookPage").GetBoolean());
        Assert.AreEqual(0, root.GetProperty("activeIntegrations").GetArrayLength());
    }

    [TestMethod]
    [DataRow("Intelliman:Role", "99")]
    [DataRow("Intelliman:Environment", "99")]
    [DataRow("Intelliman:PipelineMode", "99")]
    public async Task InvalidBoundSelectionPreventsHostStartup(string key, string value)
    {
        Dictionary<string, string?> settings = CreateSettings("Edge", "TEST");
        settings[key] = value;
        await using ScaffoldServerFactory factory = new("Production", settings);

        ArgumentException exception = Assert.ThrowsExactly<ArgumentException>(() => factory.CreateClient());

        StringAssert.Contains(exception.Message, key);
    }

    [TestMethod]
    [DataRow("Intelliman:Watchers:FacebookPage:AccessMode")]
    [DataRow("Intelliman:Watchers:FacebookPage:ContentScope")]
    public async Task UnsupportedEnabledFacebookScopePreventsHostStartup(string key)
    {
        Dictionary<string, string?> settings = CreateSettings("Edge", "TEST");
        settings["Intelliman:Watchers:FacebookPage:Enabled"] = "true";
        settings[key] = "99";
        await using ScaffoldServerFactory factory = new("Production", settings);

        ArgumentException exception = Assert.ThrowsExactly<ArgumentException>(() => factory.CreateClient());

        StringAssert.Contains(exception.Message, "public third-party Pages and Page-authored posts");
    }

    [TestMethod]
    [DataRow("Intelliman:Role", "Worker")]
    [DataRow("Intelliman:Watchers:FacebookPage:Enabled", "malformed-boolean")]
    [DataRow("Intelliman:Watchers:FacebookPage:AccessMode", "ManagedPage")]
    [DataRow("Intelliman:Watchers:FacebookPage:ContentScope", "AllPosts")]
    public async Task MalformedActiveConfigurationPreventsHostStartup(string key, string value)
    {
        Dictionary<string, string?> settings = CreateSettings("Edge", "TEST");
        settings["Intelliman:Watchers:FacebookPage:Enabled"] = "true";
        settings[key] = value;
        await using ScaffoldServerFactory factory = new("Production", settings);

        InvalidOperationException exception = Assert.ThrowsExactly<InvalidOperationException>(() => factory.CreateClient());

        StringAssert.Contains(exception.Message, key);
    }

    private static Dictionary<string, string?> CreateSettings(string role, string environment)
    {
        return new Dictionary<string, string?>
        {
            ["Intelliman:Role"] = role,
            ["Intelliman:Environment"] = environment,
            ["Intelliman:PipelineMode"] = "Direct",
            ["OTEL_EXPORTER_OTLP_ENDPOINT"] = null,
            ["APPLICATIONINSIGHTS_CONNECTION_STRING"] = null,
            ["Logging:LogLevel:Default"] = "Warning"
        };
    }
}