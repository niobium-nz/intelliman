using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Intelliman.Contracts.Poc;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.Messaging.Dapr;
using Niobium.Platform;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class DaprAdapterTests
{
    // Exercise the published adapter with the existing wire shape and the real platform HTTP defaults.
    // Only synthetic messages and loopback endpoints are involved. No workflow or hosted worker runs.
    [TestMethod]
    public async Task DispatchContractRoundTripsThroughThePublishedAdapterAsync()
    {
        WebApplicationBuilder builder = WebApplication.CreateBuilder();
        builder.AddContainerServiceDefaults();
        builder.WebHost.UseUrls("http://127.0.0.1:0");
        builder.Logging.ClearProviders();
        Capture capture = new();
        builder.Services.AddSingleton<IDaprQueueHandler<DispatchPostCommand>>(capture);
        await using WebApplication receiver = builder.Build();
        DaprQueue<DispatchPostCommand> inbound = new("test-receiver");
        receiver.MapDaprQueue(inbound, "test-edge", "test-publisher");
        await receiver.StartAsync();
        using HttpClient client = new() { BaseAddress = new Uri(receiver.Urls.Single()) };
        JsonElement subscriptions = await client.GetFromJsonAsync<JsonElement>("/dapr/subscribe");
        Assert.AreEqual(1, subscriptions.GetArrayLength());
        JsonElement subscription = subscriptions[0];
        Assert.AreEqual("dispatchpostcommand", subscription.GetProperty("topic").GetString());
        Assert.AreEqual("test-receiver", subscription.GetProperty("pubsubname").GetString());

        WebApplicationBuilder sidecarBuilder = WebApplication.CreateSlimBuilder();
        sidecarBuilder.WebHost.UseUrls("http://127.0.0.1:0");
        sidecarBuilder.Logging.ClearProviders();
        await using WebApplication sidecar = sidecarBuilder.Build();
        JsonElement posted = default;
        sidecar.MapPost("/v1.0/publish/test-publisher/dispatchpostcommand", (JsonElement data) =>
        {
            posted = data.Clone();
            return Results.NoContent();
        });
        await sidecar.StartAsync();

        WebApplicationBuilder producer = WebApplication.CreateBuilder();
        producer.AddContainerServiceDefaults();
        producer.Logging.ClearProviders();
        producer.Services.AddDaprQueuePublisher(new DaprQueue<DispatchPostCommand>("test-publisher"),
            new Uri(sidecar.Urls.Single()).Port);
        await using WebApplication edge = producer.Build();
        IDaprQueuePublisher<DispatchPostCommand> publisher = edge.Services.GetRequiredService<IDaprQueuePublisher<DispatchPostCommand>>();
        Guid id = Guid.NewGuid();
        DispatchPostCommand command = new(1, id, "adapter-only", "synthetic-v1",
            new RelayPost("synthetic", id.ToString("N"), "Synthetic\n🌿"), [new DestinationReference("no-send")]);
        await publisher.PublishAsync(command);
        Assert.AreEqual(id, posted.GetProperty("jobId").GetGuid());
        Assert.IsFalse(posted.GetProperty("post").TryGetProperty("media", out _));
        using HttpResponseMessage callback = await client.PostAsJsonAsync(subscription.GetProperty("route").GetString(), new
        {
            specversion = "1.0",
            id = Guid.NewGuid().ToString("D"),
            source = "test-edge",
            type = "com.dapr.event.sent",
            pubsubname = "test-publisher",
            topic = "dispatchpostcommand",
            datacontenttype = "application/json",
            data = posted
        });
        Assert.AreEqual(HttpStatusCode.OK, callback.StatusCode);
        JsonElement result = await callback.Content.ReadFromJsonAsync<JsonElement>();
        Assert.AreEqual("SUCCESS", result.GetProperty("status").GetString());
        DispatchPostCommand received = capture.Messages.Single();
        Assert.IsTrue(JsonElement.DeepEquals(posted, JsonSerializer.SerializeToElement(received, JsonSerializerOptions.Web)));
        Assert.AreEqual(command.Post.Text, received.Post.Text);
        Assert.AreEqual("no-send", received.Destinations.Single().DestinationId);
    }

    private sealed class Capture : IDaprQueueHandler<DispatchPostCommand>
    {
        internal List<DispatchPostCommand> Messages { get; } = [];

        public Task HandleAsync(DispatchPostCommand message, CancellationToken cancellationToken)
        {
            this.Messages.Add(message);
            return Task.CompletedTask;
        }
    }
}
