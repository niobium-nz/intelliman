// TEST history evidence only; no worker, route, queue or provider operations.
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstdtest'
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource edge 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-storage-test-identity'
}
resource coverage 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: 'SourceHistoryCoverage'
  properties: {}
}
resource watermarks 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: 'SourceHistoryWatermarks'
  properties: {}
}
var writer = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
resource coverageGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: coverage
  name: guid(coverage.id, edge.id, writer)
  properties: {
    roleDefinitionId: writer
    principalId: edge.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource watermarkGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: watermarks
  name: guid(watermarks.id, edge.id, writer)
  properties: {
    roleDefinitionId: writer
    principalId: edge.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
