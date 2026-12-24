// Closed TEST-only resource projection. No worker, queue traffic, settlement,
// source/provider or account is configured or activated by this template.
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstdtest'
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource publications 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' existing = {
  parent: tables
  name: 'PublicationIntents'
}
resource targets 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' existing = {
  parent: tables
  name: 'TargetDeliveries'
}
resource repairs 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: 'DeadLetterRepairIntents'
  properties: {}
}
resource blobs 'Microsoft.Storage/storageAccounts/blobServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource media 'Microsoft.Storage/storageAccounts/blobServices/containers@2024-01-01' existing = {
  parent: blobs
  name: 'intelliman-media'
}
resource bus 'Microsoft.ServiceBus/namespaces@2024-01-01' existing = {
  name: 'intelliman-sb-test'
}
resource dispatch 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' existing = {
  parent: bus
  name: 'dispatchpostcommand'
}
resource dispatcher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-dispatcher-test-identity'
}
resource operator 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: 'intelliman-recovery-operator-test-identity'
  location: storage.location
}
var tableReader = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','76199698-9eea-4c19-bc75-cec21354c6b6')
var tableWriter = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
var blobReader = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','2a2b9908-6ea1-4ae2-8e65-a410df84e7d1')
var receiver = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0')
resource operatorPublications 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(publications.id,operator.id,tableReader)
  scope: publications
  properties: {
    roleDefinitionId: tableReader
    principalId: operator.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource operatorTargets 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(targets.id,operator.id,tableReader)
  scope: targets
  properties: {
    roleDefinitionId: tableReader
    principalId: operator.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource operatorRepairs 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(repairs.id,operator.id,tableWriter)
  scope: repairs
  properties: {
    roleDefinitionId: tableWriter
    principalId: operator.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource dispatcherRead 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(repairs.id,dispatcher.id,tableReader)
  scope: repairs
  properties: {
    roleDefinitionId: tableReader
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource operatorMedia 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(media.id,operator.id,blobReader)
  scope: media
  properties: {
    roleDefinitionId: blobReader
    principalId: operator.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
// Azure's native receiver role permits more than peek. The dedicated
// operator implementation exposes no settlement/redrive methods.
resource operatorPeek 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(dispatch.id,operator.id,receiver)
  scope: dispatch
  properties: {
    roleDefinitionId: receiver
    principalId: operator.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
