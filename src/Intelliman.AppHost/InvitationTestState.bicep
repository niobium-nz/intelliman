// #172 resource projection only: no owner-selected producer, recipient,
// consent service, group or provider adapter has been authorized.
// A disabled Basic queue and private audit Table are distinct from relay.
resource bus 'Microsoft.ServiceBus/namespaces@2024-01-01' existing = {
  name: 'intelliman-sb-test'
}
resource queue 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' = {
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
  name: 'intellimanstdtest'
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource audits 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: 'InvitationAudits'
  properties: {}
}
// No app, component, sender/receiver grant, identity or activation until an
// independently verified consent issuer and real owning-provider scope exist.
