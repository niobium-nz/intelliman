// Opt-in TEST durable monitor/intent state only. Does not configure an email
// recipient, grant provider credentials, activate apps or send notifications.
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstdtest'
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource state 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: 'SessionRecoveryNotices'
  properties: {}
}
resource edge 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-storage-test-identity'
}
resource dispatcher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-dispatcher-test-identity'
}
var writer = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
resource edgeGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(state.id,edge.id,writer)
  scope: state
  properties: {
    principalId: edge.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: writer
  }
}
resource dispatcherGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(state.id,dispatcher.id,writer)
  scope: state
  properties: {
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: writer
  }
}
