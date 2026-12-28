using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Intelliman.Contracts.Invitations;
using Intelliman.Core.Invitations;
using Intelliman.Server.Invitations;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Routing;
using Microsoft.Extensions.DependencyInjection;
using Niobium.Messaging;
using Niobium.Messaging.Dapr;
#if INTELLIMAN_WAHA_INVITATION
using Niobium.WhatsApp.Waha;
using System.Net.Http.Json;
using Intelliman.Server.Direct;
using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
using Microsoft.Extensions.Configuration;
#endif

namespace Intelliman.Server.Tests;
[TestClass]
public sealed partial class InvitationExecutionTests
{
    private static readonly DateTimeOffset Now=new(2026,12,25,0,0,0,TimeSpan.Zero);
    private const string Number="+12025550100", Code="FictionalCodeNotReal";
    private static readonly string Digest=new('a',64);
    private static readonly string Link=Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes("https://chat.whatsapp.com/"+Code)));
    private static readonly InviteBinding Binding=new("sender","group",Digest,Link,true,InviteMode.ExistingLink);
    private static readonly InvitationPolicy Policy=new("TEST",[Binding],[("producer","sender","group")],true);
    private sealed class Clock:TimeProvider{internal DateTimeOffset UtcNow=Now;public override DateTimeOffset GetUtcNow()=>UtcNow;}
    private sealed class Consents(InvitationAdmission admission,InviteWhatsAppGroupMemberCommand command):IInvitationConsentReader
    {
        internal bool Revoked,Unavailable,MissingVerifiedTime=false;
        internal Action? AfterRead;
        internal int Reads;
        public Task<InvitationConsent?> ReadAsync(string env,string producer,string recipient,string binding,CancellationToken token)
        {
            Reads++;
            if(Unavailable)throw new IOException("fictional consent unavailable");
            var reply = Task.FromResult<InvitationConsent?>(new(env,producer,admission.RecipientCommitment(env,command),binding,new string('c',64),MissingVerifiedTime?default:Now,Now.AddMinutes(5),true,!Revoked,Revoked));
            AfterRead?.Invoke();
            return reply;
        }
    }
    private sealed class Store:IInvitationAuditStore
    {
        private InvitationAudit? saved;
        internal int Reservations;
        internal CancellationToken FinalWriteToken;
        internal bool LoseClaim,Limited,LoseFinalWrite,RaceFinalWrite;
        public Task<InvitationAudit?> ReadAsync(string env,Guid id,CancellationToken token)=>Task.FromResult(saved);
        public Task<bool> TryCreateAsync(InvitationAudit record,CancellationToken token)
        { if(saved!=null)return Task.FromResult(false);saved=record with {StoreETag="tag0"};return Task.FromResult(true); }
        public Task<bool> TryReplaceAsync(InvitationAudit expected,InvitationAudit replacement,CancellationToken token)
        {if(saved!=expected)return Task.FromResult(false);
            if (expected.State == InviteState.Submitting)
            {
                FinalWriteToken = token;
                token.ThrowIfCancellationRequested();
            }
            if(LoseFinalWrite&&expected.State==InviteState.Submitting&&replacement.State==InviteState.Accepted)
                throw new IOException("fictional final write lost before commit");
            if(RaceFinalWrite&&expected.State==InviteState.Submitting&&replacement.State==InviteState.Unknown)
            {
                var winner=InvitationAdmission.Record(expected,expected.Version,new(InviteProviderDecision.Accepted,new string('d',64)));
                saved=winner with {StoreETag="tag"+winner.Version};return Task.FromResult(false);
            }
            saved=replacement with {StoreETag="tag"+replacement.Version};return Task.FromResult(true);}
        public Task<InviteReserveStatus> TryReserveAsync(InvitationAudit expected,InvitationAudit claimed,DateTimeOffset hour,int p,int g,CancellationToken token)
        {
            if(Limited)return Task.FromResult(InviteReserveStatus.RateLimited);
            if(saved!=expected)return Task.FromResult(InviteReserveStatus.Conflict);
            saved=claimed with {StoreETag="tag"+claimed.Version};Reservations++;
            if(LoseClaim)throw new IOException("fictional lost claim response");
            return Task.FromResult(InviteReserveStatus.Reserved);
        }
    }
    private sealed class Wire:IExistingLinkWire
    {
        internal int Reads,Sends;
        internal Action? OnObservation;
        internal Func<CancellationToken, Task<InvitationProviderResult>>? AwaitReply;
        internal bool Lost,WrongLink,Member,Unavailable;
        public Task<ExistingLinkObservation> ObserveAsync(InviteWhatsAppGroupMemberCommand command,InvitationAudit audit,CancellationToken token)
        {
            Reads++;
            if(Unavailable)throw new IOException("fictional preflight unavailable");
            OnObservation?.Invoke();
            var proof=new InvitationRuntimeProof("TEST","sender",Digest,WrongLink?new string('b',64):Link,audit.RecipientCommitment,Now,true,true,
                Member?InviteContactState.VerifiedMember:InviteContactState.VerifiedNonMember);
            return Task.FromResult(new ExistingLinkObservation(proof));
        }
        public Task<InvitationProviderResult> SendPrivateInviteOnceAsync(InviteWhatsAppGroupMemberCommand command,InvitationAudit claimed,CancellationToken token)
        {
            Sends++;Assert.AreEqual(Number,command.MobileNumber);Assert.AreEqual(command.CommandId,claimed.CommandId);
            Assert.AreEqual(InviteState.Submitting,claimed.State);Assert.AreEqual(Link,claimed.Binding!.ExistingLinkDigest);
            if (AwaitReply != null) return AwaitReply(token);
            if(Lost)throw new IOException("fictional uncertain send");
            return Task.FromResult(new InvitationProviderResult(InviteProviderDecision.Accepted,new string('d',64)));
        }
    }
    private static (InvitationExecution Runner,Store Store,Wire Wire,Consents Consent,InviteWhatsAppGroupMemberCommand Command,Clock Clock) Fixture()
    {
        var command=new InviteWhatsAppGroupMemberCommand(1,Guid.NewGuid(),Number,"group","sender",Now,Now.AddMinutes(10));
        var admission=new InvitationAdmission(new byte[32],"fixture");
        var store=new Store();var wire=new Wire();var consent=new Consents(admission,command);var clock=new Clock();var provider=new ExistingLinkInvitation(wire,clock);
        return(new InvitationExecution(admission,store,consent,provider,provider,clock),store,wire,consent,command,clock);
    }
    [TestMethod]
    public async Task AcceptedPrivateInvitationHasSingleProviderActionAndNoReplay()
    {
        var f=Fixture();
        Assert.AreEqual(InvitationExecutionResult.Terminal,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        Assert.AreEqual(InvitationExecutionResult.Terminal,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        Assert.AreEqual(1,f.Wire.Sends);Assert.AreEqual(1,f.Store.Reservations);
        var audit=(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!;
        Assert.AreEqual(InviteState.Accepted,audit.State);
        var json=JsonSerializer.Serialize(audit);
        Assert.IsFalse(json.Contains(Number,StringComparison.Ordinal));Assert.IsFalse(json.Contains(Code,StringComparison.Ordinal));
    }
    [TestMethod]
    public async Task LostSendAndLostReservationNeverAuthorizeRepeat()
    {
        var f=Fixture();f.Wire.Lost=true;
        await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default);await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default);
        Assert.AreEqual(1,f.Wire.Sends);Assert.AreEqual(InviteState.Unknown,(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!.State);
        f=Fixture();f.Store.LoseClaim=true;
        await Assert.ThrowsExactlyAsync<IOException>(()=>f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default);
        Assert.AreEqual(0,f.Wire.Sends);Assert.AreEqual(InviteState.Submitting,(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!.State);
    }
    // #172. Overlap a second delivery with a real pending submit task. No provider
    // response or elapsed wall-clock time is needed to drive either outcome.
    [TestMethod]
    [DataRow(true)]
    [DataRow(false)]
    public async Task RedeliveryDuringSubmitCannotRepeatAnInvitationAfterCancellationOrTimeout(bool cancelCaller)
    {
        var f = Fixture();
        using var caller = new CancellationTokenSource();
        var submitted = new TaskCompletionSource<CancellationToken>(TaskCreationOptions.RunContinuationsAsynchronously);
        var response = new TaskCompletionSource<InvitationProviderResult>(TaskCreationOptions.RunContinuationsAsynchronously);
        f.Wire.AwaitReply = token =>
        {
            submitted.TrySetResult(token);
            return response.Task.WaitAsync(token);
        };

        var limit = TimeSpan.FromSeconds(5);
        var first = f.Runner.ExecuteAsync(Policy, "producer", f.Command, caller.Token);
        try
        {
            var submitToken = await submitted.Task.WaitAsync(limit);
            var pending = (await f.Store.ReadAsync("TEST", f.Command.CommandId, default))!;
            Assert.AreEqual(InviteState.Submitting, pending.State);
            int consentReads = f.Consent.Reads, providerReads = f.Wire.Reads;
            Assert.AreEqual(InvitationExecutionResult.Terminal,
                await f.Runner.ExecuteAsync(Policy, "producer", f.Command, default).WaitAsync(limit));
            Assert.IsFalse(first.IsCompleted);
            Assert.AreEqual(pending, await f.Store.ReadAsync("TEST", f.Command.CommandId, default));

            if (cancelCaller)
                caller.Cancel();
            else
                response.SetException(new TimeoutException("Fictional provider response timed out."));

            Assert.AreEqual(InvitationExecutionResult.Terminal, await first.WaitAsync(limit));
            Assert.AreEqual(cancelCaller, submitToken.IsCancellationRequested);
            Assert.IsTrue(f.Store.FinalWriteToken.CanBeCanceled);
            Assert.AreNotEqual(caller.Token, f.Store.FinalWriteToken);
            Assert.AreNotEqual(submitToken, f.Store.FinalWriteToken);

            var final = (await f.Store.ReadAsync("TEST", f.Command.CommandId, default))!;
            Assert.AreEqual(InviteState.Unknown, final.State);
            Assert.AreEqual(pending.Version + 1, final.Version);
            Assert.AreEqual(1, final.Attempts);
            Assert.IsNull(final.ProviderReceiptDigest);
            Assert.IsNull(final.SubmitUntil);
            Assert.AreEqual(InvitationExecutionResult.Terminal,
                await f.Runner.ExecuteAsync(Policy, "producer", f.Command, default).WaitAsync(limit));
            Assert.AreEqual(final, await f.Store.ReadAsync("TEST", f.Command.CommandId, default));
            Assert.AreEqual(consentReads, f.Consent.Reads);
            Assert.AreEqual(providerReads, f.Wire.Reads);
            Assert.AreEqual(1, f.Store.Reservations);
            Assert.AreEqual(1, f.Wire.Sends);
        }
        finally
        {
            response.TrySetCanceled();
        }
    }

    [TestMethod]
    public async Task ExpiredLostClaimOrFinalWriteBecomesUnknownWithoutSecondProviderAction()
    {
        foreach(bool lostClaim in new[]{true,false})
        {
            var f=Fixture();f.Store.LoseClaim=lostClaim;f.Store.LoseFinalWrite=!lostClaim;
            await Assert.ThrowsExactlyAsync<IOException>(()=>f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
            var before=(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!;
            Assert.AreEqual(InviteState.Submitting,before.State);
            Assert.AreEqual(lostClaim?0:1,f.Wire.Sends);
            int consentReads=f.Consent.Reads, providerReads=f.Wire.Reads;
            f.Clock.UtcNow=before.SubmitUntil!.Value.AddSeconds(9);
            Assert.AreEqual(InvitationExecutionResult.Terminal,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
            Assert.AreEqual(InviteState.Submitting,(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!.State);
            f.Clock.UtcNow=before.SubmitUntil.Value.AddSeconds(10);
            Assert.AreEqual(InvitationExecutionResult.Terminal,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
            var after=(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!;
            Assert.AreEqual(InviteState.Unknown,after.State);
            Assert.AreEqual(before.Version+1,after.Version);Assert.AreEqual(1,after.Attempts);
            Assert.AreEqual(before.RequestCommitment,after.RequestCommitment);Assert.AreEqual(before.ConsentReference,after.ConsentReference);
            Assert.IsNull(after.ProviderReceiptDigest);Assert.IsNull(after.SubmitUntil);
            Assert.AreEqual(lostClaim?0:1,f.Wire.Sends);Assert.AreEqual(providerReads,f.Wire.Reads);Assert.AreEqual(consentReads,f.Consent.Reads);
            Assert.AreEqual(InvitationExecutionResult.Terminal,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
            Assert.AreEqual(1,f.Store.Reservations);
        }
    }
    [TestMethod]
    public async Task CompetingKnownReceiptWinsExpiredUnknownConditionalTransition()
    {
        var f=Fixture();f.Store.LoseFinalWrite=true;
        await Assert.ThrowsExactlyAsync<IOException>(()=>f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        var before=(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!;
        f.Clock.UtcNow=before.SubmitUntil!.Value.AddSeconds(10);f.Store.RaceFinalWrite=true;f.Consent.Unavailable=true;
        Assert.AreEqual(InvitationExecutionResult.Terminal,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        var after=(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!;
        Assert.AreEqual(InviteState.Accepted,after.State);Assert.AreEqual(new string('d',64),after.ProviderReceiptDigest);
        Assert.AreEqual(before.Version+1,after.Version);Assert.AreEqual(1,f.Wire.Sends);
    }
    [TestMethod]
    public async Task TerminalReplayDoesNotRequireConsentServiceOrChangeKnownAcceptance()
    {
        var f=Fixture();
        await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default);
        var accepted=(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!;
        int reads=f.Consent.Reads,providerReads=f.Wire.Reads;
        f.Consent.Unavailable=true;f.Clock.UtcNow=Now.AddMinutes(6);
        Assert.AreEqual(InvitationExecutionResult.Terminal,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        Assert.AreEqual(accepted,(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!);
        Assert.AreEqual(reads,f.Consent.Reads);Assert.AreEqual(providerReads,f.Wire.Reads);Assert.AreEqual(1,f.Wire.Sends);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Runner.ExecuteAsync(Policy,"other",f.Command,default));
        Assert.AreEqual(reads,f.Consent.Reads);
    }
    [TestMethod]
    public async Task ChangedLinkMemberRevocationAndQuotaNeverSend()
    {
        foreach(int kind in Enumerable.Range(0,4))
        {
            var f=Fixture();
            f.Wire.WrongLink=kind==0;f.Wire.Member=kind==1;f.Consent.Revoked=kind==2;f.Store.Limited=kind==3;
            await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default);
            Assert.AreEqual(0,f.Wire.Sends);
            Assert.AreEqual(new[]{InviteState.PolicyRefused,InviteState.AlreadyMember,InviteState.OptedOut,InviteState.RateLimited}[kind],(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!.State);
        }
    }
    [TestMethod]
    [DataRow(InviteState.Repointed)]
    [DataRow(InviteState.Unauthorized)]
    [DataRow(InviteState.Disabled)]
    [DataRow(InviteState.Expired)]
    public async Task DeferredInvitationSettlesChangedScopeWithoutLookingUpPriorConsent(InviteState expected)
    {
        var f = Fixture();
        f.Wire.Unavailable = true;
        Assert.AreEqual(InvitationExecutionResult.RetryBeforeSubmit,
            await f.Runner.ExecuteAsync(Policy, "producer", f.Command, default));
        var before = (await f.Store.ReadAsync("TEST", f.Command.CommandId, default))!;
        Assert.AreEqual(InviteState.Ready, before.State);
        Assert.AreEqual(1, before.PreflightDeferrals);

        var changed = expected switch
        {
            InviteState.Repointed => Policy with { Bindings = [Binding with { BindingDigest = new string('b', 64) }] },
            InviteState.Unauthorized => Policy with { Producers = [] },
            InviteState.Disabled => Policy with { Enabled = false },
            _ => Policy
        };
        if (expected == InviteState.Expired)
        {
            Assert.IsTrue(before.ExpiresAt < f.Command.ExpiresAt);
            f.Clock.UtcNow = before.ExpiresAt;
        }
        f.Wire.Unavailable = false;
        f.Consent.Unavailable = true;
        int reads = f.Consent.Reads, observations = f.Wire.Reads;
        Assert.AreEqual(InvitationExecutionResult.Terminal,
            await f.Runner.ExecuteAsync(changed, "producer", f.Command, default));
        var after = (await f.Store.ReadAsync("TEST", f.Command.CommandId, default))!;
        Assert.AreEqual(expected, after.State);
        Assert.AreEqual(before.Version + 1, after.Version);
        Assert.AreEqual(before.Binding, after.Binding);
        Assert.AreEqual(before.ConsentReference, after.ConsentReference);
        Assert.AreEqual(0, after.Attempts);

        // Restoring the original configuration cannot revive the closed command.
        Assert.AreEqual(InvitationExecutionResult.Terminal,
            await f.Runner.ExecuteAsync(Policy, "producer", f.Command, default));
        Assert.AreEqual(after, await f.Store.ReadAsync("TEST", f.Command.CommandId, default));
        Assert.AreEqual(reads, f.Consent.Reads);
        Assert.AreEqual(observations, f.Wire.Reads);
        Assert.AreEqual(0, f.Store.Reservations);
        Assert.AreEqual(0, f.Wire.Sends);
    }

    [TestMethod]
    public async Task InvitationThatExpiresDuringPreflightStopsBeforeAnotherConsentRead()
    {
        var f = Fixture();
        f.Wire.OnObservation = () =>
        {
            f.Clock.UtcNow = Now.AddMinutes(5);
            f.Consent.Unavailable = true;
        };
        Assert.AreEqual(InvitationExecutionResult.Terminal,
            await f.Runner.ExecuteAsync(Policy, "producer", f.Command, default));
        var saved = (await f.Store.ReadAsync("TEST", f.Command.CommandId, default))!;
        Assert.AreEqual(InviteState.Expired, saved.State);
        Assert.AreEqual(saved.ExpiresAt, f.Clock.UtcNow);
        Assert.AreEqual(1, f.Wire.Reads);
        Assert.AreEqual(0, f.Store.Reservations);
        Assert.AreEqual(0, f.Wire.Sends);
    }

    [TestMethod]
    public async Task DeferredInvitationStillRequiresCurrentConsentWhenScopeIsUnchanged()
    {
        var f = Fixture();
        f.Wire.Unavailable = true;
        Assert.AreEqual(InvitationExecutionResult.RetryBeforeSubmit,
            await f.Runner.ExecuteAsync(Policy, "producer", f.Command, default));
        var before = await f.Store.ReadAsync("TEST", f.Command.CommandId, default);
        int observations = f.Wire.Reads;
        f.Wire.Unavailable = false;
        f.Consent.Unavailable = true;
        await Assert.ThrowsExactlyAsync<IOException>(() => f.Runner.ExecuteAsync(Policy, "producer", f.Command, default));
        Assert.AreEqual(before, await f.Store.ReadAsync("TEST", f.Command.CommandId, default));

        f.Consent.Unavailable = false;
        f.Consent.Revoked = true;
        Assert.AreEqual(InvitationExecutionResult.Terminal,
            await f.Runner.ExecuteAsync(Policy, "producer", f.Command, default));
        Assert.AreEqual(InviteState.OptedOut, (await f.Store.ReadAsync("TEST", f.Command.CommandId, default))!.State);
        Assert.AreEqual(observations, f.Wire.Reads);
        Assert.AreEqual(0, f.Store.Reservations);
        Assert.AreEqual(0, f.Wire.Sends);
    }

    [TestMethod]
    [DataRow(true)]
    [DataRow(false)]
    public async Task DeferredInvitationRetainsObservedOptOutWithoutAnotherIssuerRead(bool issuerFailsNext)
    {
        var f = Fixture();
        f.Wire.Unavailable = true;
        Assert.AreEqual(InvitationExecutionResult.RetryBeforeSubmit,
            await f.Runner.ExecuteAsync(Policy, "producer", f.Command, default));
        var before = (await f.Store.ReadAsync("TEST", f.Command.CommandId, default))!;
        int reads = f.Consent.Reads, observations = f.Wire.Reads;

        f.Wire.Unavailable = false;
        f.Consent.Revoked = true;
        f.Consent.AfterRead = () =>
        {
            // The next lookup would fail or return the original enabled grant.
            f.Consent.Unavailable = issuerFailsNext;
            f.Consent.Revoked = false;
        };
        Assert.AreEqual(InvitationExecutionResult.Terminal,
            await f.Runner.ExecuteAsync(Policy, "producer", f.Command, default));
        var settled = (await f.Store.ReadAsync("TEST", f.Command.CommandId, default))!;
        Assert.AreEqual(InviteState.OptedOut, settled.State);
        Assert.AreEqual(before.Version + 1, settled.Version);
        Assert.AreEqual(before.PreflightDeferrals, settled.PreflightDeferrals);
        Assert.AreEqual(before.ConsentReference, settled.ConsentReference);
        Assert.AreEqual(0, settled.Attempts);

        Assert.AreEqual(InvitationExecutionResult.Terminal,
            await f.Runner.ExecuteAsync(Policy, "producer", f.Command, default));
        Assert.AreEqual(settled, await f.Store.ReadAsync("TEST", f.Command.CommandId, default));
        Assert.AreEqual(reads + 1, f.Consent.Reads);
        Assert.AreEqual(observations, f.Wire.Reads);
        Assert.AreEqual(0, f.Store.Reservations);
        Assert.AreEqual(0, f.Wire.Sends);
    }

    [TestMethod]
    [DataRow(true)]
    [DataRow(false)]
    public async Task RevocationDuringPreflightPreventsReservationEvenIfObservationFails(bool observationFails)
    {
        var f = Fixture();
        f.Wire.OnObservation = () =>
        {
            f.Consent.Revoked = true;
            if (observationFails) throw new IOException("Fictional preflight unavailable.");
        };
        Assert.AreEqual(InvitationExecutionResult.Terminal,
            await f.Runner.ExecuteAsync(Policy, "producer", f.Command, default));
        var settled = (await f.Store.ReadAsync("TEST", f.Command.CommandId, default))!;
        Assert.AreEqual(InviteState.OptedOut, settled.State);
        Assert.AreEqual(0, settled.PreflightDeferrals);
        Assert.AreEqual(1, f.Wire.Reads);
        Assert.AreEqual(0, f.Store.Reservations);
        Assert.AreEqual(0, f.Wire.Sends);
    }

    [TestMethod]
    public async Task BoundedRetryBeforeAnySubmitThenTerminal()
    {
        var f=Fixture();f.Wire.Unavailable=true;
        Assert.AreEqual(InvitationExecutionResult.RetryBeforeSubmit,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        Assert.AreEqual(InvitationExecutionResult.RetryBeforeSubmit,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        Assert.AreEqual(InvitationExecutionResult.Terminal,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        Assert.AreEqual(0,f.Wire.Sends);
    }
    [TestMethod]
    public async Task ActualMappedDaprPairAcceptsOnlyExactDedicatedInvitationEnvelope()
    {
        var f=Fixture();var builder=WebApplication.CreateSlimBuilder();
        builder.Services.AddSingleton(f.Runner);builder.Services.AddSingleton(new InvitationWorkerScope(Policy,"producer"));
        builder.Services.AddScoped<IMessageHandler<InviteWhatsAppGroupMemberCommand>,InvitationQueueHandler>();
        await using var app=builder.Build();
        new InvitationSubscription("invitation-bus","producer-app","producer-invitations").Map(app);
        var endpoint=((IEndpointRouteBuilder)app).DataSources.SelectMany(d=>d.Endpoints).OfType<RouteEndpoint>().Single(e=>e.RoutePattern.RawText=="/dapr/receive");
        async Task<string> Invoke(string sender,string component,string topic)
        {
            await using var scope=app.Services.CreateAsyncScope();var ctx=new DefaultHttpContext{RequestServices=scope.ServiceProvider};
            ctx.Connection.RemoteIpAddress=IPAddress.Loopback;ctx.Request.ContentType="application/cloudevents+json";
            ctx.Request.Body=new MemoryStream(JsonSerializer.SerializeToUtf8Bytes(new{specversion="1.0",type="com.dapr.event.sent",id="fixture",source=sender,pubsubname=component,topic,datacontenttype="application/json",data=f.Command},JsonSerializerOptions.Web));
            ctx.Response.Body=new MemoryStream();await endpoint.RequestDelegate!(ctx);
            return JsonDocument.Parse(((MemoryStream)ctx.Response.Body).ToArray()).RootElement.GetProperty("status").GetString()!;
        }
        Assert.AreEqual("RETRY",await Invoke("wrong","producer-invitations",InviteWhatsAppGroupMemberCommand.Queue));
        Assert.AreEqual("RETRY",await Invoke("producer-app","wrong",InviteWhatsAppGroupMemberCommand.Queue));
        Assert.AreEqual("RETRY",await Invoke("producer-app","producer-invitations","dispatchpostcommand"));
        Assert.AreEqual(0,f.Wire.Sends);
        Assert.AreEqual("SUCCESS",await Invoke("producer-app","producer-invitations",InviteWhatsAppGroupMemberCommand.Queue));
        Assert.AreEqual("SUCCESS",await Invoke("producer-app","producer-invitations",InviteWhatsAppGroupMemberCommand.Queue));
        Assert.AreEqual(1,f.Wire.Sends);
    }

#if INTELLIMAN_WAHA_INVITATION
    private sealed class ProviderWire:DelegatingHandler
    {
        internal bool Lost,Member,Unmapped,WrongLink,NotAdmin;
        internal int Reads,Posts,Contacts;
        internal Action? DuringSecondContact;
        internal const string Slot="im-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",Group="12345@g.us";
        internal static readonly string Fingerprint=Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes("900@c.us")));
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken token)
        {
            Assert.AreEqual("127.0.0.1",req.RequestUri!.Host);
            Assert.AreEqual("fictional-key",req.Headers.GetValues("X-Api-Key").Single());
            string path=Uri.UnescapeDataString(req.RequestUri.PathAndQuery);
            if(req.Method==HttpMethod.Post)
            {
                Assert.AreEqual("/api/sendText",path);Posts++;
                using var body=JsonDocument.Parse(await req.Content!.ReadAsByteArrayAsync(token));
                Assert.AreEqual(Slot,body.RootElement.GetProperty("session").GetString());
                Assert.AreEqual(Number[1..]+"@c.us",body.RootElement.GetProperty("chatId").GetString());
                Assert.AreEqual("You are invited to join this WhatsApp group if you wish: https://chat.whatsapp.com/"+Code,body.RootElement.GetProperty("text").GetString());
                Assert.IsFalse(body.RootElement.GetProperty("linkPreview").GetBoolean());
                if(Lost)throw new IOException("fictional lost response");
                return new(HttpStatusCode.Created){Content=JsonContent.Create(new{key=new{id="fictional-receipt",remoteJid=Number[1..]+"@s.whatsapp.net",fromMe=true}})};
            }
            Assert.AreEqual(HttpMethod.Get,req.Method);Reads++;
            HttpContent result;
            if(path=="/api/server/version")result=JsonContent.Create(new{version="2026.11.1",engine="NOWEB"});
            else if(path=="/api/sessions/"+Slot)result=JsonContent.Create(new{name=Slot,status="WORKING",config=new{noweb=new{store=new{enabled=false}},webhooks=Array.Empty<string>()}});
            else if(path=="/api/sessions/"+Slot+"/me")result=JsonContent.Create(new{id="900@c.us",lid="901@lid"});
            else if(path=="/api/"+Slot+"/groups/"+Group+"/participants/v2")result=JsonContent.Create(new[]{
                new{id="901@lid",pn=(string?)"900@c.us",role=NotAdmin?"participant":"admin"},
                new{id="902@lid",pn=Unmapped?null:Member?Number[1..]+"@c.us":"903@c.us",role="participant"}});
            else if(path=="/api/"+Slot+"/groups/"+Group+"/invite-code")result=JsonContent.Create(WrongLink?"OtherFictionalCode":Code);
            else if(path=="/api/contacts/check-exists?phone="+Number[1..]+"&session="+Slot)
            {
                Contacts++;if(Contacts==2)DuringSecondContact?.Invoke();
                result=JsonContent.Create(new{numberExists=true,chatId=Number[1..]+"@c.us"});
            }
            else throw new AssertFailedException("Unexpected test provider path");
            return new(HttpStatusCode.OK){Content=result};
        }
    }
    private sealed class ActualFixture : IAsyncDisposable
    {
        internal readonly Store Audit=new();
        internal readonly ProviderWire Provider=new();
        internal readonly Consents Consent;
        internal readonly InvitationExecution Runner;
        internal readonly ScopedExistingLinkWire Wire;
        internal readonly InviteWhatsAppGroupMemberCommand Command;
        internal readonly InvitationPolicy Policy;
        internal readonly InvitationAdmission Admission=new(new byte[32],"fixture");
        private readonly ServiceProvider host;
        internal ActualFixture(bool wrongBinding=false)
        {
            Command=new(1,Guid.NewGuid(),Number,"group","sender",Now,Now.AddMinutes(10));
            Consent=new(Admission,Command);
            string binding=CatalogDispatchBindings.BindingDigest("sender","group",ProviderWire.Group,ProviderWire.Fingerprint);
            Policy=new("TEST",[new("sender","group",wrongBinding?Digest:binding,Link,true,InviteMode.ExistingLink)],
                [("producer","sender","group")],true);
            var services=new ServiceCollection().AddWahaExistingLinkInvitation("fictional-key",ProviderWire.Slot);
            services.AddHttpClient(typeof(IWahaExistingLinkInvitation).FullName!).AddHttpMessageHandler(()=>Provider);
            host=services.BuildServiceProvider();
            Wire=new(host.GetRequiredService<IWahaExistingLinkInvitation>(),Admission,Audit,Consent,Policy,"sender",ProviderWire.Fingerprint,
                new Dictionary<string,string>{{"group",ProviderWire.Group}},new Clock());
            var typed=new ExistingLinkInvitation(Wire,new Clock());
            Runner=new(Admission,Audit,Consent,typed,typed,new Clock());
        }
        public async ValueTask DisposeAsync(){await host.DisposeAsync();Provider.Dispose();}
    }
    [TestMethod]
    public async Task ActualTypedInvitationAdapterRechecksExactConsentAndDurableClaimBeforeSingleFixedProviderSend()
    {
        await using var f=new ActualFixture();
        Assert.AreEqual(InvitationExecutionResult.Terminal,await f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default));
        var saved=(await f.Audit.ReadAsync("TEST",f.Command.CommandId,default))!;
        Assert.AreEqual(InviteState.Accepted,saved.State);Assert.AreEqual(1,f.Provider.Posts);Assert.AreEqual(2,f.Provider.Contacts);
        Assert.AreEqual(1,f.Audit.Reservations);
        Assert.AreEqual(InvitationExecutionResult.Terminal,await f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default));
        Assert.AreEqual(1,f.Provider.Posts);
        var audit=JsonSerializer.Serialize(saved);
        Assert.DoesNotContain(Number,audit);Assert.DoesNotContain(Code,audit);Assert.DoesNotContain(ProviderWire.Group,audit);
    }
    [TestMethod]
    public async Task ActualTypedInvitationNeverSendsOnConsentRevokedAfterClaimOrChangedLinkOrUnknownMembership()
    {
        await using(var f=new ActualFixture())
        {
            f.Provider.DuringSecondContact=()=>f.Consent.Revoked=true;
            await f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default);
            Assert.AreEqual(1,f.Audit.Reservations);Assert.AreEqual(0,f.Provider.Posts);
            Assert.AreEqual(InviteState.ProviderRefused,(await f.Audit.ReadAsync("TEST",f.Command.CommandId,default))!.State);
        }
        await using(var f=new ActualFixture())
        {
            f.Provider.DuringSecondContact=()=>{
                var current=f.Audit.ReadAsync("TEST",f.Command.CommandId,default).GetAwaiter().GetResult()!;
                Assert.IsTrue(f.Audit.TryReplaceAsync(current,current with{Version=current.Version+1,State=InviteState.Unknown},default).GetAwaiter().GetResult());
            };
            await f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default);
            Assert.AreEqual(1,f.Audit.Reservations);Assert.AreEqual(0,f.Provider.Posts);
            Assert.AreEqual(InviteState.Unknown,(await f.Audit.ReadAsync("TEST",f.Command.CommandId,default))!.State);
        }
        await using(var f=new ActualFixture())
        {
            f.Provider.WrongLink=true;
            await f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default);
            Assert.AreEqual(0,f.Provider.Posts);Assert.AreEqual(InviteState.PolicyRefused,(await f.Audit.ReadAsync("TEST",f.Command.CommandId,default))!.State);
        }
        await using(var f=new ActualFixture())
        {
            f.Provider.NotAdmin=true;
            await f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default);
            Assert.AreEqual(0,f.Provider.Posts);Assert.AreEqual(InviteState.PolicyRefused,(await f.Audit.ReadAsync("TEST",f.Command.CommandId,default))!.State);
        }
        await using(var f=new ActualFixture())
        {
            f.Provider.Member=true;
            await f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default);
            Assert.AreEqual(0,f.Provider.Posts);Assert.AreEqual(InviteState.AlreadyMember,(await f.Audit.ReadAsync("TEST",f.Command.CommandId,default))!.State);
        }
        await using(var f=new ActualFixture())
        {
            f.Provider.Unmapped=true;
            for(int i=0;i<3;i++)await f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default);
            Assert.AreEqual(0,f.Provider.Posts);Assert.AreEqual(InviteState.Unknown,(await f.Audit.ReadAsync("TEST",f.Command.CommandId,default))!.State);
        }
        await using(var f=new ActualFixture(wrongBinding:true))
        {
            await f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default);
            Assert.AreEqual(0,f.Provider.Reads);Assert.AreEqual(0,f.Provider.Posts);
        }
    }
    [TestMethod]
    public async Task ActualAdapterRefusesMissingVerifiedTimeAfterClaimBeforeProviderAction()
    {
        await using var f=new ActualFixture();
        f.Provider.DuringSecondContact=()=>f.Consent.MissingVerifiedTime=true;
        await f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default);
        Assert.AreEqual(1,f.Audit.Reservations);Assert.AreEqual(0,f.Provider.Posts);
        Assert.AreEqual(InviteState.ProviderRefused,(await f.Audit.ReadAsync("TEST",f.Command.CommandId,default))!.State);
    }
    [TestMethod]
    public async Task ActualAdapterLostProviderResponseAndLostClaimRemainNoReplay()
    {
        await using(var f=new ActualFixture())
        {
            f.Provider.Lost=true;
            await f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default);
            await f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default);
            Assert.AreEqual(1,f.Provider.Posts);Assert.AreEqual(InviteState.Unknown,(await f.Audit.ReadAsync("TEST",f.Command.CommandId,default))!.State);
        }
        await using(var f=new ActualFixture())
        {
            f.Audit.LoseClaim=true;
            await Assert.ThrowsExactlyAsync<IOException>(()=>f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default));
            await f.Runner.ExecuteAsync(f.Policy,"producer",f.Command,default);
            Assert.AreEqual(0,f.Provider.Posts);Assert.AreEqual(InviteState.Submitting,(await f.Audit.ReadAsync("TEST",f.Command.CommandId,default))!.State);
        }
    }

    private sealed class PrivateGuardWire:DelegatingHandler
    {
        internal int Observe,Prepare,Commit;
        internal bool WrongProof,Lose;
        internal Action? OnPrepare;
        internal static readonly string Ticket=new('e',64);
        internal static readonly string Key=new('a',64);
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken token)
        {
            Assert.AreEqual(HttpMethod.Post,req.Method);Assert.AreEqual("127.0.0.1",req.RequestUri!.Host);Assert.AreEqual(3000,req.RequestUri.Port);
            Assert.AreEqual(Key,req.Headers.GetValues("X-Api-Key").Single());Assert.IsFalse(req.Headers.ExpectContinue??false);
            using var json=JsonDocument.Parse(await req.Content!.ReadAsByteArrayAsync(token));var body=json.RootElement;
            string path=req.RequestUri.AbsolutePath;
            var proof=new {eligibility="Eligible",owningIdentityVerified=true,linkVerified=true};
            object response;
            if(path=="/api/intelliman/invitation/commit")
            {
                Commit++;Assert.AreEqual(1,body.EnumerateObject().Count());Assert.AreEqual(Ticket,body.GetProperty("ticket").GetString());
                if(Lose)throw new IOException("fictional ambiguous response");
                response=new{outcome="Accepted",receiptDigest=new string('f',64)};
            }
            else
            {
                Assert.AreEqual(4,body.EnumerateObject().Count());Assert.AreEqual(ProviderWire.Group,body.GetProperty("group").GetString());
                Assert.AreEqual(ProviderWire.Fingerprint,body.GetProperty("accountFingerprint").GetString());
                Assert.AreEqual(Link,body.GetProperty("existingLinkDigest").GetString());Assert.AreEqual(Number,body.GetProperty("mobileNumber").GetString());
                if(path=="/api/intelliman/invitation/observe"){Observe++;response=proof;}
                else {Assert.AreEqual("/api/intelliman/invitation/prepare",path);Prepare++;OnPrepare?.Invoke();response=new{observation=proof,ticket=Ticket};}
            }
            var r=new HttpResponseMessage(HttpStatusCode.OK){Content=JsonContent.Create(response)};
            r.Headers.Add("X-Intelliman-Guard",WrongProof?"owned-v1":"invitation-v1");r.Headers.Add("X-Intelliman-Catalog-Account",ProviderWire.Fingerprint);return r;
        }
    }
    private static Dictionary<string,string?> WorkerConfig(string scope="TEST")=>new()
    {
        ["Intelliman:Invitation:Enabled"]="true",["Intelliman:Invitation:OwningAppName"]=NativeApp(scope),
        ["Intelliman:Storage:ApplicationState"]=$"https://fiction{scope.ToLowerInvariant()}.table.core.windows.net",["Intelliman:Invitation:Producer"]="producer",
        ["Intelliman:Invitation:PublisherApp"]="producer-app",["Intelliman:Invitation:PublisherComponent"]="producer-invitations",
        ["Intelliman:Invitation:Component"]="invitation-bus",["Intelliman:Invitation:CommitmentKeyVersion"]="fixture",
        ["Intelliman:Invitation:Groups:group:Enabled"]="true",["Intelliman:Invitation:Groups:group:ExistingLinkDigest"]=Link,
        ["Intelliman:WhatsApp:AccountAlias"]="sender",["Intelliman:WhatsApp:CatalogAccountFingerprint"]=ProviderWire.Fingerprint,
        ["Intelliman:Destinations:group:GroupId"]=ProviderWire.Group,
        ["WHATSAPP_SENDER_GUARD_KEY"]=PrivateGuardWire.Key,
        ["INTELLIMAN_INVITATION_COMMITMENT_KEY"]=Convert.ToBase64String(new byte[32]),
        ["AZURE_CLIENT_ID"]=scope=="TEST"?"10000000-0000-0000-0000-000000000001":"20000000-0000-0000-0000-000000000002"
    };
    private static string NativeApp(string scope)=>scope=="TEST"?"fictional-orchid":"fictional-maple";
    private static HostProfile InvitationProfile(DeploymentEnvironment stage=DeploymentEnvironment.Test)
        =>HostProfile.Create(new IntellimanOptions{Environment=stage,Role=HostRole.Dispatcher});

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public void InvitationWorkerDefaultOffAndCannotEnableWithoutActualConsentReaderOrSeparateRole(string scope)
    {
        Assert.IsFalse(InvitationWorkerRegistration.Register(WebApplication.CreateSlimBuilder(),InvitationProfile()));
        var b=WebApplication.CreateSlimBuilder();b.Configuration.AddInMemoryCollection(WorkerConfig(scope));
        Assert.ThrowsExactly<InvalidOperationException>(()=>InvitationWorkerRegistration.Register(b,InvitationProfile(Enum.Parse<DeploymentEnvironment>(scope,true)),()=>NativeApp(scope)));
        var command=new InviteWhatsAppGroupMemberCommand(1,Guid.NewGuid(),Number,"group","sender",Now,Now.AddMinutes(10));
        b.Services.AddSingleton<IInvitationConsentReader>(new Consents(new InvitationAdmission(new byte[32],"fixture"),command));
        Assert.ThrowsExactly<InvalidOperationException>(()=>InvitationWorkerRegistration.Register(b,InvitationProfile(DeploymentEnvironment.Local),()=>NativeApp(scope)));
        var profile=InvitationProfile(Enum.Parse<DeploymentEnvironment>(scope,true));
        b.Configuration["CONTAINER_APP_NAME"]=NativeApp(scope);
        Assert.ThrowsExactly<InvalidOperationException>(()=>InvitationWorkerRegistration.Register(b,profile,()=>null));
        Assert.ThrowsExactly<InvalidOperationException>(()=>InvitationWorkerRegistration.Register(b,profile,()=>NativeApp(scope=="TEST"?"PROD":"TEST")));
        b.Configuration["Intelliman:Storage:ApplicationState"]="https://fiction.table.core.windows.net/path";
        Assert.ThrowsExactly<InvalidOperationException>(()=>InvitationWorkerRegistration.Register(b,profile,()=>NativeApp(scope)));
        b.Configuration["Intelliman:Storage:ApplicationState"]=WorkerConfig(scope)["Intelliman:Storage:ApplicationState"];
        b.Configuration["Intelliman:Invitation:PublisherApp"]=NativeApp(scope);
        Assert.ThrowsExactly<InvalidOperationException>(()=>InvitationWorkerRegistration.Register(b,profile,()=>NativeApp(scope)));
        b.Configuration["Intelliman:Invitation:PublisherApp"]="producer-app";
        b.Configuration["Intelliman:Dispatch:Enabled"]="true";
        Assert.ThrowsExactly<InvalidOperationException>(()=>InvitationWorkerRegistration.Register(b,InvitationProfile(Enum.Parse<DeploymentEnvironment>(scope,true)),()=>NativeApp(scope)));
        b.Configuration["Intelliman:Dispatch:Enabled"]="false";
        foreach(string key in new[]{"Relay:PublicationRecovery:Enabled","Relay:DurableDispatch:Enabled",
            "Relay:HistoryRecovery:TargetEnabled","Relay:HistoryRecovery:WhatsAppEnabled","Relay:HistoryRecovery:Enabled",
            "Relay:SessionNotices:Enabled","Relay:PublicationOutbox:Enabled","Relay:PreprocessSource:Enabled",
            "Relay:PreprocessorDispatch:Enabled","Relay:DurableDispatch:RepairExecution:Enabled",
            "WhatsApp:LegacyCatalog:Enabled","Watchers:WhatsApp:Enabled","Watchers:FacebookPage:Enabled"})
        {
            b.Configuration["Intelliman:"+key]="true";
            Assert.ThrowsExactly<InvalidOperationException>(()=>InvitationWorkerRegistration.Register(b,InvitationProfile(Enum.Parse<DeploymentEnvironment>(scope,true)),()=>NativeApp(scope)));
            b.Configuration["Intelliman:"+key]="false";
        }
        b.Configuration["Intelliman:Invitation:Groups:group:Enabled"]="false";
        Assert.ThrowsExactly<InvalidOperationException>(()=>InvitationWorkerRegistration.Register(b,InvitationProfile(Enum.Parse<DeploymentEnvironment>(scope,true)),()=>NativeApp(scope)));
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task InvitationOnlyCompositionMapsTypedDaprQueueAndCommitsOnceAfterIndependentConsentCheck(string scope)
    {
        async Task Exercise(bool revoke,bool lose)
        {
            var command=new InviteWhatsAppGroupMemberCommand(1,Guid.NewGuid(),Number,"group","sender",Now,Now.AddMinutes(10));
            var consent=new Consents(new InvitationAdmission(new byte[32],"fixture"),command);
            var store=new Store();using var guard=new PrivateGuardWire{Lose=lose};
            if(revoke)guard.OnPrepare=()=>consent.Revoked=true;
            var b=WebApplication.CreateSlimBuilder();b.Configuration.AddInMemoryCollection(WorkerConfig(scope));
            b.Services.AddSingleton<IInvitationConsentReader>(consent);
            Assert.IsTrue(InvitationWorkerRegistration.Register(b,InvitationProfile(Enum.Parse<DeploymentEnvironment>(scope,true)),()=>NativeApp(scope)));
            b.Services.AddSingleton<IInvitationAuditStore>(store);b.Services.AddSingleton<TimeProvider>(new Clock());
            b.Services.AddHttpClient(nameof(CatalogInvitationClient)).AddHttpMessageHandler(()=>guard);
            await using var app=b.Build();InvitationWorkerRegistration.Map(app);
            Assert.IsNull(app.Services.GetService<IWahaSender>());Assert.IsNull(app.Services.GetService<IWahaReader>());
            var endpoint=((IEndpointRouteBuilder)app).DataSources.SelectMany(d=>d.Endpoints).OfType<RouteEndpoint>()
                .Single(e=>e.RoutePattern.RawText=="/dapr/receive");
            async Task<string> Invoke(string source,string topic)
            {
                await using var requestScope=app.Services.CreateAsyncScope();var ctx=new DefaultHttpContext{RequestServices=requestScope.ServiceProvider};
                ctx.Connection.RemoteIpAddress=IPAddress.Loopback;ctx.Request.ContentType="application/cloudevents+json";
                ctx.Request.Body=new MemoryStream(JsonSerializer.SerializeToUtf8Bytes(new{specversion="1.0",type="com.dapr.event.sent",
                    id="fiction",source,pubsubname="producer-invitations",topic,datacontenttype="application/json",data=command},JsonSerializerOptions.Web));
                ctx.Response.Body=new MemoryStream();await endpoint.RequestDelegate!(ctx);
                return JsonDocument.Parse(((MemoryStream)ctx.Response.Body).ToArray()).RootElement.GetProperty("status").GetString()!;
            }
            Assert.AreEqual("RETRY",await Invoke("wrong",InviteWhatsAppGroupMemberCommand.Queue));
            Assert.AreEqual("RETRY",await Invoke("producer-app","dispatchpostcommand"));
            Assert.AreEqual(0,guard.Observe);
            Assert.AreEqual("SUCCESS",await Invoke("producer-app",InviteWhatsAppGroupMemberCommand.Queue));
            Assert.AreEqual("SUCCESS",await Invoke("producer-app",InviteWhatsAppGroupMemberCommand.Queue));
            Assert.AreEqual(1,guard.Observe);Assert.AreEqual(1,guard.Prepare);
            Assert.AreEqual(revoke?0:1,guard.Commit);
            var saved=(await store.ReadAsync(scope,command.CommandId,default))!;
            Assert.AreEqual(scope,saved.Environment);
            Assert.AreEqual(revoke?InviteState.ProviderRefused:lose?InviteState.Unknown:InviteState.Accepted,saved.State);
            Assert.AreEqual(1,store.Reservations);
        }
        await Exercise(false,false);await Exercise(true,false);await Exercise(false,true);
    }
    [TestMethod]
    public async Task InvitationTypedGuardClientRejectsOrdinaryProofBeforeCommit()
    {
        using var wire=new PrivateGuardWire{WrongProof=true};
        var services=new ServiceCollection();CatalogInvitationClient.Register(services,PrivateGuardWire.Key,ProviderWire.Fingerprint);
        services.AddHttpClient(nameof(CatalogInvitationClient)).AddHttpMessageHandler(()=>wire);
        await using var host=services.BuildServiceProvider();await using var scope=host.CreateAsyncScope();
        var provider=scope.ServiceProvider.GetRequiredService<IWahaExistingLinkInvitation>();
        var request=new WahaExistingLinkRequest(ProviderWire.Group,ProviderWire.Fingerprint,Link,Number);
        Assert.AreEqual(WahaInvitationEligibility.Unavailable,(await provider.ObserveAsync(request)).Eligibility);
        Assert.AreEqual(WahaInvitationOutcome.RefusedBeforeSubmit,(await provider.SubmitOnceAsync(request,_=>Task.FromResult(true))).Outcome);
        Assert.AreEqual(0,wire.Commit);
    }
#endif
}
