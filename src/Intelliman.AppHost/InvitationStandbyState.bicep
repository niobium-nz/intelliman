// #185 common inert role foundation. No account, app, consent issuer,
// queue grant, Data Contributor, or activation. Only a separately protected
// Incremental-mode deployment may set provision=true after exact live what-if
// and verifying environment resources. Never Complete mode or an active queue.
@minLength(6)
@maxLength(50)
param messagingNamespaceName string
@minLength(3)
@maxLength(24)
param applicationStateStorageName string
param provision bool = false

resource bus 'Microsoft.ServiceBus/namespaces@2024-01-01' existing = {
  name: messagingNamespaceName
}
resource queue 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' = if (provision) {
  parent: bus
  name: 'invitewhatsappgroupmembercommand'
  properties: {
    status: 'Disabled'
    defaultMessageTimeToLive: 'PT15M'
    maxDeliveryCount: 3
    lockDuration: 'PT1M'
    deadLetteringOnMessageExpiration: false
    enablePartitioning: false
    requiresSession: false
    requiresDuplicateDetection: false
    maxSizeInMegabytes: 1024
  }
}
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: applicationStateStorageName
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource audits 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = if (provision) {
  parent: tables
  name: 'InvitationAudits'
  properties: {}
}
