using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Invitations;
using Intelliman.Core.Invitations;
using Niobium.Messaging;
using Niobium.Messaging.Dapr;

namespace Intelliman.Server.Invitations;

// Single configured producer pair per private invitation host. The handler
// authorizes the producer selected by this exact Dapr endpoint, not a command field.
// No registration in Program/default host until real consent/provider acceptance.
internal sealed class InvitationSubscription(string component, string publisherApp, string publisherComponent)
{
    internal void Map(IEndpointRouteBuilder app)
    {
        var queue=new DaprQueue<InviteWhatsAppGroupMemberCommand>(SourceIdentity.RequireAlias(component));
        app.MapDaprQueue(queue,SourceIdentity.RequireAlias(publisherApp),SourceIdentity.RequireAlias(publisherComponent));
    }
}
internal sealed record InvitationWorkerScope(InvitationPolicy Policy,string Producer);
internal sealed class InvitationQueueHandler(InvitationWorkerScope scope, InvitationExecution execution)
    : IMessageHandler<InviteWhatsAppGroupMemberCommand>
{
    public async Task HandleAsync(InviteWhatsAppGroupMemberCommand command,CancellationToken cancellationToken)
    {
        if(await execution.ExecuteAsync(scope.Policy,scope.Producer,command,cancellationToken)==InvitationExecutionResult.RetryBeforeSubmit)
            throw new InvalidOperationException("Invitation preflight retry.");
    }
}
