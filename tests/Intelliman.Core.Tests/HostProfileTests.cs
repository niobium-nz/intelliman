using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
using Microsoft.VisualStudio.TestTools.UnitTesting;

[assembly: Parallelize(Scope = ExecutionScope.MethodLevel)]

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class HostProfileTests
{
    [TestMethod]
    public void DefaultConfigurationStartsAnInactiveLocalEdge()
    {
        HostProfile profile = HostProfile.Create(new IntellimanOptions());

        Assert.AreEqual(DeploymentEnvironment.Local, profile.Environment);
        Assert.AreEqual(HostRole.Edge, profile.Role);
        Assert.AreEqual(PipelineMode.Direct, profile.PipelineMode);
        Assert.IsFalse(profile.WhatsAppWatcherConfigured);
        Assert.IsFalse(profile.FacebookPageWatcherConfigured);
    }

    [TestMethod]
    [DataRow(HostRole.Edge, DeploymentEnvironment.Local)]
    [DataRow(HostRole.Edge, DeploymentEnvironment.Test)]
    [DataRow(HostRole.Edge, DeploymentEnvironment.Prod)]
    [DataRow(HostRole.Dispatcher, DeploymentEnvironment.Local)]
    [DataRow(HostRole.Dispatcher, DeploymentEnvironment.Test)]
    [DataRow(HostRole.Dispatcher, DeploymentEnvironment.Prod)]
    [DataRow(HostRole.Preprocessor, DeploymentEnvironment.Local)]
    [DataRow(HostRole.Preprocessor, DeploymentEnvironment.Test)]
    [DataRow(HostRole.Preprocessor, DeploymentEnvironment.Prod)]
    public void SameApplicationAcceptsEachRoleAndEnvironment(HostRole role, DeploymentEnvironment environment)
    {
        IntellimanOptions options = new()
        {
            Role = role,
            Environment = environment
        };

        HostProfile profile = HostProfile.Create(options);

        Assert.AreEqual((role, environment, PipelineMode.Direct),
            (profile.Role, profile.Environment, profile.PipelineMode));
    }

    [TestMethod]
    [DataRow(HostRole.Edge, true, false, true, false)]
    [DataRow(HostRole.Edge, false, true, false, true)]
    [DataRow(HostRole.Edge, true, true, true, true)]
    [DataRow(HostRole.Dispatcher, true, true, false, false)]
    [DataRow(HostRole.Preprocessor, true, true, false, false)]
    public void WatcherSelectionBelongsOnlyToTheEdge(
        HostRole role, bool whatsAppEnabled, bool facebookEnabled,
        bool expectedWhatsApp, bool expectedFacebook)
    {
        IntellimanOptions options = new() { Role = role };
        options.Watchers.WhatsApp.Enabled = whatsAppEnabled;
        options.Watchers.FacebookPage.Enabled = facebookEnabled;

        HostProfile profile = HostProfile.Create(options);

        Assert.AreEqual((expectedWhatsApp, expectedFacebook),
            (profile.WhatsAppWatcherConfigured, profile.FacebookPageWatcherConfigured));
    }

    [TestMethod]
    [DataRow(HostRole.Dispatcher)]
    [DataRow(HostRole.Preprocessor)]
    public void CloudRolesDoNotRequireAnEdgeWatcherConfiguration(HostRole role)
    {
        IntellimanOptions options = new() { Role = role, Watchers = null! };

        HostProfile profile = HostProfile.Create(options);

        Assert.IsFalse(profile.WhatsAppWatcherConfigured);
        Assert.IsFalse(profile.FacebookPageWatcherConfigured);
    }

    [TestMethod]
    [DataRow(HostRole.Dispatcher)]
    [DataRow(HostRole.Preprocessor)]
    public void CloudRolesIgnoreAnIrrelevantFacebookScope(HostRole role)
    {
        IntellimanOptions options = new() { Role = role };
        options.Watchers.FacebookPage.Enabled = true;
        options.Watchers.FacebookPage.AccessMode = (FacebookPageAccessMode)99;
        options.Watchers.FacebookPage.ContentScope = (FacebookPageContentScope)99;

        HostProfile profile = HostProfile.Create(options);

        Assert.IsFalse(profile.FacebookPageWatcherConfigured);
    }

    [TestMethod]
    public void DisabledFacebookDoesNotBlockAnIndependentWhatsAppWatcher()
    {
        IntellimanOptions options = new();
        options.Watchers.WhatsApp.Enabled = true;
        options.Watchers.FacebookPage.AccessMode = (FacebookPageAccessMode)99;
        options.Watchers.FacebookPage.ContentScope = (FacebookPageContentScope)99;

        HostProfile profile = HostProfile.Create(options);

        Assert.IsTrue(profile.WhatsAppWatcherConfigured);
        Assert.IsFalse(profile.FacebookPageWatcherConfigured);
    }

    [TestMethod]
    [DataRow("Environment", 0)]
    [DataRow("Environment", 99)]
    [DataRow("Role", 0)]
    [DataRow("Role", -1)]
    [DataRow("PipelineMode", 0)]
    [DataRow("PipelineMode", 99)]
    public void UnknownTopLevelSelectionFailsInsteadOfFallingBack(string selection, int value)
    {
        IntellimanOptions options = new();
        switch (selection)
        {
            case "Environment":
                options.Environment = (DeploymentEnvironment)value;
                break;
            case "Role":
                options.Role = (HostRole)value;
                break;
            case "PipelineMode":
                options.PipelineMode = (PipelineMode)value;
                break;
            default:
                Assert.Fail("The test must name a supported configuration selection.");
                break;
        }

        ArgumentException exception = Assert.ThrowsExactly<ArgumentException>(() => HostProfile.Create(options));

        StringAssert.Contains(exception.Message, $"Intelliman:{selection}");
        Assert.AreEqual("options", exception.ParamName);
    }

    [TestMethod]
    [DataRow(0, 1)]
    [DataRow(99, 1)]
    [DataRow(1, 0)]
    [DataRow(1, 99)]
    [DataRow(99, 99)]
    public void EnabledFacebookRejectsScopeOutsidePublicPageAuthoredPosts(int accessMode, int contentScope)
    {
        IntellimanOptions options = new();
        options.Watchers.FacebookPage.Enabled = true;
        options.Watchers.FacebookPage.AccessMode = (FacebookPageAccessMode)accessMode;
        options.Watchers.FacebookPage.ContentScope = (FacebookPageContentScope)contentScope;

        ArgumentException exception = Assert.ThrowsExactly<ArgumentException>(() => HostProfile.Create(options));

        StringAssert.Contains(exception.Message, "public third-party Pages and Page-authored posts");
    }

    [TestMethod]
    [DataRow("Watchers", "Edge watcher configuration")]
    [DataRow("WhatsApp", "WhatsApp watcher switch")]
    [DataRow("FacebookPage", "Facebook Page watcher switch")]
    public void MissingEdgeConfigurationBlocksAreRejected(string block, string expectedMessage)
    {
        IntellimanOptions options = new();
        switch (block)
        {
            case "Watchers":
                options.Watchers = null!;
                break;
            case "WhatsApp":
                options.Watchers.WhatsApp = null!;
                break;
            case "FacebookPage":
                options.Watchers.FacebookPage = null!;
                break;
            default:
                Assert.Fail("The test must name an Edge configuration block.");
                break;
        }

        ArgumentException exception = Assert.ThrowsExactly<ArgumentException>(() => HostProfile.Create(options));

        StringAssert.Contains(exception.Message, expectedMessage);
    }

    [TestMethod]
    public void NullConfigurationIsRejected()
    {
        ArgumentNullException exception = Assert.ThrowsExactly<ArgumentNullException>(() => HostProfile.Create(null!));

        Assert.AreEqual("options", exception.ParamName);
    }

    [TestMethod]
    public void ActiveProfileIsASnapshotOfValidatedConfiguration()
    {
        IntellimanOptions options = new()
        {
            Role = HostRole.Edge,
            Environment = DeploymentEnvironment.Test
        };
        options.Watchers.FacebookPage.Enabled = true;
        HostProfile original = HostProfile.Create(options);

        options.Environment = DeploymentEnvironment.Prod;
        options.Role = HostRole.Dispatcher;
        options.PipelineMode = (PipelineMode)99;
        options.Watchers.WhatsApp.Enabled = true;
        options.Watchers.FacebookPage.Enabled = false;
        options.Watchers = new WatcherOptions();

        Assert.AreEqual((HostRole.Edge, DeploymentEnvironment.Test, PipelineMode.Direct),
            (original.Role, original.Environment, original.PipelineMode));
        Assert.IsFalse(original.WhatsAppWatcherConfigured);
        Assert.IsTrue(original.FacebookPageWatcherConfigured);
    }
}