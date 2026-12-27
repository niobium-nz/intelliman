// IM-111 (#17, #185). Unbound model for offline comparison only.
// Preserve the two independent state preparations and existing grant IDs.
// Any future use requires separate ownership checks and an Incremental plan.
targetScope = 'resourceGroup'

param provisionNotices bool = false
param provisionControl bool = false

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

var admitted = resourceGroup().id == owningResourceGroupId && resourceGroup().location == owningResourceGroupLocation && toLower(edgeStorageIdentityName) != toLower(dispatcherIdentityName)
var noticesEnabled = provisionNotices && admitted
var controlEnabled = provisionControl && admitted
var writer = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')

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

resource notices 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = if (noticesEnabled) {
  parent: tables
  name: 'SessionRecoveryNotices'
  properties: {}
}
resource edgeNoticeGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (noticesEnabled) {
  name: guid(notices.id, edge.id, writer)
  scope: notices
  properties: {
    roleDefinitionId: writer
    principalId: edge.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource dispatcherNoticeGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (noticesEnabled) {
  name: guid(notices.id, dispatcher.id, writer)
  scope: notices
  properties: {
    roleDefinitionId: writer
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource control 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = if (controlEnabled) {
  parent: tables
  name: 'RecoveryControl'
  properties: {}
}
resource dispatcherControlGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (controlEnabled) {
  name: guid(control.id, dispatcher.id, writer)
  scope: control
  properties: {
    roleDefinitionId: writer
    principalId: dispatcher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
