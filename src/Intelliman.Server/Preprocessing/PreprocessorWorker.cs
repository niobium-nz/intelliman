using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Direct;
using Intelliman.Core.Preprocessing;
using Niobium.Messaging.Dapr;

namespace Intelliman.Server.Preprocessing;

internal sealed class PreprocessorWorker(PreprocessInputProcessor processor,PreprocessorSettings settings,
    VersionedRewrite rewrite,PublicationOutbox dispatch,IPublicationIntentStore dispatchRows,
    IPublicationPayloadStore payloads,EdgeRoutes routes,ILogger<PreprocessorWorker> logger)
    : IDaprQueueHandler<PreprocessPostCommand>
{
    public async Task HandleAsync(PreprocessPostCommand message,CancellationToken token)
    {
        var key=SourceObservation.Identity(message.Original.Post.Source,message.Original.Post.ProviderPostId);
        if(!await ProcessAsync(new(key.Source,key.Post),message,token))
            throw new InvalidOperationException("Preprocess input remains pending or requires attention.");
    }

    internal Task<bool> ProcessAsync(PublicationKey key,PreprocessPostCommand? message,CancellationToken token)
        =>processor.ProcessAsync(key,message,ProcessFrozenAsync,token);

    private async Task ProcessFrozenAsync(PreprocessPostCommand original,CancellationToken token)
    {
        SavedRewrite saved=await rewrite.PrepareAsync(original,settings.Resolve(original),token);
        VersionedRewrite.VerifyDispatch(saved,original,saved.Dispatch);
        PublicationIntent stored=await dispatch.CaptureAsync(saved.Dispatch,token);
        var row=await dispatchRows.ReadAsync(stored.Source,stored.Post,token)
            ??throw new InvalidDataException("Transformed dispatch custody is unavailable.");
        DispatchPostCommand frozen=PublicationIntentTransitions.Decode(row.Intent,
            await payloads.ReadAsync(row.Intent.PayloadSha256,row.Intent.PayloadLength,token));
        VersionedRewrite.VerifyDispatch(saved,original,frozen);
        try
        {
            // A failed send to the next queue does not lose the verified transformed
            // dispatch intent; the independent Dispatcher recovery owns that handoff.
            _=await dispatch.TryPublishAsync(stored.Source,stored.Post,TimeSpan.FromMinutes(2),token,routes.Admits);
        }
        catch(OperationCanceledException) when(token.IsCancellationRequested){throw;}
        catch(Exception){logger.LogWarning("Rewritten dispatch remains in durable publication custody.");}
    }
}

internal sealed class PreprocessRecoveryHostedService(IServiceScopeFactory scopes,TimeProvider clock,
    ILogger<PreprocessRecoveryHostedService> logger):BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        try
        {
            while(!stoppingToken.IsCancellationRequested)
            {
                try
                {
                    await using var scope=scopes.CreateAsyncScope();
                    var scan=scope.ServiceProvider.GetRequiredService<TablePreprocessScan>();
                    var worker=scope.ServiceProvider.GetRequiredService<PreprocessorWorker>();
                    using var pageBudget=new CancellationTokenSource(TimeSpan.FromMinutes(2),clock);
                    using var linked=CancellationTokenSource.CreateLinkedTokenSource(stoppingToken,pageBudget.Token);
                    var cursor=await scan.ReadCursorAsync(linked.Token);
                    // One bounded page per sweep. A cancelled sweep does not advance;
                    // rows reached again are CAS-protected, including during broker retry.
                    var page=await scan.ReadPageAsync(cursor?.Continuation,5,linked.Token);
                    int completed=0,errors=0;
                    foreach(var key in page.Keys)
                    {
                        linked.Token.ThrowIfCancellationRequested();
                        try{if(await worker.ProcessAsync(key,null,linked.Token))completed++;}
                        catch(OperationCanceledException) when(linked.IsCancellationRequested){throw;}
                        catch(Exception){errors++;}
                    }
                    _=await scan.AdvanceAsync(cursor,page.Continuation,linked.Token);
                    logger.LogInformation("Preprocess sweep examined {Count}, completed {Completed}, errors {Errors}.",page.Keys.Count,completed,errors);
                }
                catch(OperationCanceledException) when(stoppingToken.IsCancellationRequested){break;}
                catch(Exception){logger.LogWarning("Bounded preprocess recovery did not complete; saved inputs remain authoritative.");}
                await Task.Delay(TimeSpan.FromSeconds(30),clock,stoppingToken);
            }
        }
        catch(OperationCanceledException) when(stoppingToken.IsCancellationRequested){}
    }
}
