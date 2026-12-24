// #23 TEST candidate only: two state tables and four resource-scoped grants.
// Existing resources and grants are not replaced; no application or rule activation.
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstdtest'
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource publications 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: 'PublicationIntents'
  properties: {}
}
resource targets 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: 'TargetDeliveries'
  properties: {}
}
resource edge 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-storage-test-identity'
}
resource dispatcher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-dispatcher-test-identity'
}
resource bus 'Microsoft.ServiceBus/namespaces@2024-01-01' existing = {
  name: 'intelliman-sb-test'
}
resource dispatch 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' existing = {
  parent: bus
  name: 'dispatchpostcommand'
}
var tableWriter = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
var sender = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '69a216fc-b8fb-44d8-bc22-1f3c2cd27a39')
resource edgeGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(publications.id, edge.id, tableWriter)
  scope: publications
  properties: {
    roleDefinitionId: tableWriter
    principalId: edge.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource dispatcherGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(publications.id, dispatcher.id, tableWriter)
  scope: publications
  properties: {
    roleDefinitionId: tableWriter
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource dispatcherTargets 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(targets.id, dispatcher.id, tableWriter)
  scope: targets
  properties: {
    roleDefinitionId: tableWriter
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource recoverySend 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(dispatch.id, dispatcher.id, sender)
  scope: dispatch
  properties: {
    roleDefinitionId: sender
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
