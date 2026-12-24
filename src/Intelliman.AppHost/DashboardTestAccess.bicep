// Read access only to the existing two source evidence tables in TEST.
// Existing PublicationIntents/TargetDeliveries/SessionRecoveryNotices grants
// remain the authority. No duplicate status store is created.
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstdtest'
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource observations 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' existing = {
  parent: tables
  name: 'SourceObservations'
}
resource pages 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' existing = {
  parent: tables
  name: 'FacebookPollProgress'
}
resource dispatcher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-dispatcher-test-identity'
}
var reader = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','76199698-9eea-4c19-bc75-cec21354c6b6')
resource observationRead 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(observations.id,dispatcher.id,reader)
  scope: observations
  properties: {
    roleDefinitionId: reader
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource pageRead 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(pages.id,dispatcher.id,reader)
  scope: pages
  properties: {
    roleDefinitionId: reader
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
