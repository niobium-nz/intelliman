// IM-111 #17. Separate administrator template. No identity, trust or service creation.
// Each switch selects one fixed identity, resource and built-in data role.
param edgePublish bool = false
param dispatcherReceive bool = false
param dispatcherMedia bool = false
param edgeMedia bool = false
param edgeObservations bool = false
param edgeProgress bool = false

resource publisher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-publisher-__STAGE__-identity'
}

resource edgeStorage 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-storage-__STAGE__-identity'
}

resource dispatcher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-dispatcher-__STAGE__-identity'
}

resource bus 'Microsoft.ServiceBus/namespaces@2024-01-01' existing = {
  name: 'intelliman-sb-__STAGE__'
}

resource dispatch 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' existing = {
  parent: bus
  name: '__QUEUE__'
}

resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstd__STAGE__'
}

resource blobs 'Microsoft.Storage/storageAccounts/blobServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}

resource media 'Microsoft.Storage/storageAccounts/blobServices/containers@2024-01-01' existing = {
  parent: blobs
  name: '__MEDIA__'
}

resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}

resource observations 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' existing = {
  parent: tables
  name: '__OBSERVATIONS__'
}

resource progress 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' existing = {
  parent: tables
  name: '__PROGRESS__'
}

var sender = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '69a216fc-b8fb-44d8-bc22-1f3c2cd27a39')
var receiver = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0')
var blobReader = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1')
var blobWriter = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'ba92f5b4-2d11-453d-a403-e96b0029c9fe')
var tableWriter = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')

resource edgePublishGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (edgePublish) {
  name: guid(dispatch.id, publisher.id, sender)
  scope: dispatch
  properties: {
    roleDefinitionId: sender
    principalId: publisher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource dispatcherReceiveGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (dispatcherReceive) {
  name: guid(dispatch.id, dispatcher.id, receiver)
  scope: dispatch
  properties: {
    roleDefinitionId: receiver
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource dispatcherMediaGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (dispatcherMedia) {
  name: guid(media.id, dispatcher.id, blobReader)
  scope: media
  properties: {
    roleDefinitionId: blobReader
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource edgeMediaGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (edgeMedia) {
  name: guid(media.id, edgeStorage.id, blobWriter)
  scope: media
  properties: {
    roleDefinitionId: blobWriter
    principalId: edgeStorage.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource edgeObservationsGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (edgeObservations) {
  name: guid(observations.id, edgeStorage.id, tableWriter)
  scope: observations
  properties: {
    roleDefinitionId: tableWriter
    principalId: edgeStorage.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource edgeProgressGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (edgeProgress) {
  name: guid(progress.id, edgeStorage.id, tableWriter)
  scope: progress
  properties: {
    roleDefinitionId: tableWriter
    principalId: edgeStorage.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
