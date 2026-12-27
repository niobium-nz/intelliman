// IM-111 (#17, #185). Offline comparison of four independent state preparations.
// Existing queue and identities only. No host, queue creation, data writes or activation.
// Verify owner and exact scoped grants before any separately authorized Incremental plan.
targetScope = 'resourceGroup'

param provisionPublication bool = false
param provisionReplay bool = false
param provisionHistory bool = false
param provisionDashboard bool = false

@minLength(1)
@maxLength(180)
param owningResourceGroupId string

@minLength(1)
@maxLength(50)
param owningResourceGroupLocation string

@minLength(3)
@maxLength(24)
param storageAccountName string

@minLength(3)
@maxLength(128)
param edgeStorageIdentityName string

@minLength(3)
@maxLength(128)
param dispatcherIdentityName string

@minLength(6)
@maxLength(50)
param serviceBusNamespaceName string

var admitted = resourceGroup().id == owningResourceGroupId && resourceGroup().location == owningResourceGroupLocation && toLower(edgeStorageIdentityName) != toLower(dispatcherIdentityName)
var publicationEnabled = provisionPublication && admitted
var replayEnabled = provisionReplay && admitted
var historyEnabled = provisionHistory && admitted
var dashboardEnabled = provisionDashboard && admitted

var tableWriter = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
var sender = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '69a216fc-b8fb-44d8-bc22-1f3c2cd27a39')
var reader = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '76199698-9eea-4c19-bc75-cec21354c6b6')

resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: storageAccountName
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource edge 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: edgeStorageIdentityName
}
resource dispatcher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: dispatcherIdentityName
}
resource bus 'Microsoft.ServiceBus/namespaces@2024-01-01' existing = {
  name: serviceBusNamespaceName
}
resource dispatch 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' existing = {
  parent: bus
  name: 'dispatchpostcommand'
}
resource observations 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' existing = {
  parent: tables
  name: 'SourceObservations'
}
resource pages 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' existing = {
  parent: tables
  name: 'FacebookPollProgress'
}

resource publications 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = if (publicationEnabled) {
  parent: tables
  name: 'PublicationIntents'
  properties: {}
}
resource targets 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = if (publicationEnabled) {
  parent: tables
  name: 'TargetDeliveries'
  properties: {}
}
resource edgeGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (publicationEnabled) {
  name: guid(publications.id, edge.id, tableWriter)
  scope: publications
  properties: {
    roleDefinitionId: tableWriter
    principalId: edge.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource dispatcherGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (publicationEnabled) {
  name: guid(publications.id, dispatcher.id, tableWriter)
  scope: publications
  properties: {
    roleDefinitionId: tableWriter
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource dispatcherTargets 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (publicationEnabled) {
  name: guid(targets.id, dispatcher.id, tableWriter)
  scope: targets
  properties: {
    roleDefinitionId: tableWriter
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource recoverySend 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (publicationEnabled) {
  name: guid(dispatch.id, dispatcher.id, sender)
  scope: dispatch
  properties: {
    roleDefinitionId: sender
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource replay 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = if (replayEnabled) {
  parent: tables
  name: 'OperatorReplayExecutions'
  properties: {}
}
resource replayGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (replayEnabled) {
  scope: replay
  name: guid(replay.id, dispatcher.id, tableWriter)
  properties: {
    roleDefinitionId: tableWriter
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource coverage 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = if (historyEnabled) {
  parent: tables
  name: 'SourceHistoryCoverage'
  properties: {}
}
resource watermarks 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = if (historyEnabled) {
  parent: tables
  name: 'SourceHistoryWatermarks'
  properties: {}
}
resource coverageGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (historyEnabled) {
  scope: coverage
  name: guid(coverage.id, edge.id, tableWriter)
  properties: {
    roleDefinitionId: tableWriter
    principalId: edge.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource watermarkGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (historyEnabled) {
  scope: watermarks
  name: guid(watermarks.id, edge.id, tableWriter)
  properties: {
    roleDefinitionId: tableWriter
    principalId: edge.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource observationRead 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (dashboardEnabled) {
  name: guid(observations.id, dispatcher.id, reader)
  scope: observations
  properties: {
    roleDefinitionId: reader
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource pageRead 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (dashboardEnabled) {
  name: guid(pages.id, dispatcher.id, reader)
  scope: pages
  properties: {
    roleDefinitionId: reader
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
