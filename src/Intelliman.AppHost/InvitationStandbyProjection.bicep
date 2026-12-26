// #185 output-only shared disabled invitation role model. Scope is durable
// identity; no runtime selection, app, queue activation, resources or grants.
@allowed(['TEST', 'PROD'])
param owningScope string
@minLength(2)
@maxLength(32)
param owningAppName string
output worker object = {
  environment: owningScope
  owningAppName: owningAppName
  role: 'Dispatcher'
  invitationEnabled: false
  ordinaryRelayEnabled: false
  ordinaryDispatchEnabled: false
  supervisorMode: 'standby'
  supervisorInvitationEnabled: false
  scale: {
    minReplicas: 0
    maxReplicas: 1
    rules: []
  }
  queue: 'invitewhatsappgroupmembercommand'
  auditTable: 'InvitationAudits'
}
