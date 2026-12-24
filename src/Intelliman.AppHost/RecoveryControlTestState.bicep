// Opt-in TEST recovery admission state only; no existing grants, accounts,
// routes, queues, scale rules or application revisions are changed.
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstdtest'
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource control 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: 'RecoveryControl'
  properties: {}
}
resource dispatcher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-dispatcher-test-identity'
}
var tableWriter = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
resource recoveryGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(control.id, dispatcher.id, tableWriter)
  scope: control
  properties: {
    roleDefinitionId: tableWriter
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
