// IM-118 exact additional replay custody in existing TEST only.
// No worker, route, account, queue, provider or gate initialization.
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstdtest'
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource replay 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: 'OperatorReplayExecutions'
  properties: {}
}
resource dispatcher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-dispatcher-test-identity'
}
var tableWriter = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
resource replayGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: replay
  name: guid(replay.id,dispatcher.id,tableWriter)
  properties: {
    roleDefinitionId: tableWriter
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
