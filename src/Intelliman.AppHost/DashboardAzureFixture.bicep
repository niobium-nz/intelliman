// Disposable #31 fictional-only TEST fixture. Deploy only to a fresh, dedicated
// rg-imdashfx-<nonce> after reviewed what-if; never an existing product group.
// This model contains no runtime endpoint, app ingress, provider or job activation.
targetScope = 'resourceGroup'

@description('Exactly 16 lowercase hexadecimal characters, independently validated before deployment.')
@minLength(16)
@maxLength(16)
param nonce string

var accountName = 'imdashfx${nonce}'
var tableNames = [
  'SourceObservations'
  'FacebookPollProgress'
  'PublicationIntents'
  'TargetDeliveries'
  'SessionRecoveryNotices'
  'RecoveryControl'
]
var tableContributor = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
var blobContributor = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','ba92f5b4-2d11-453d-a403-e96b0029c9fe')

resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' = {
  name: accountName
  location: resourceGroup().location
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  tags: {
    purpose: 'intelliman-fictional-dashboard-fixture'
    environment: 'TEST'
    nonce: nonce
  }
  properties: {
    supportsHttpsTrafficOnly: true
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
    defaultToOAuthAuthentication: true
    // Public Azure Storage HTTPS service only, with OAuth data-plane RBAC.
    // No public application ingress, anonymous data or account keys.
    publicNetworkAccess: 'Enabled'
    networkAcls: {
      bypass: 'None'
      defaultAction: 'Allow'
    }
  }
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' = {
  parent: storage
  name: 'default'
  properties: {}
}
resource fixtureTables 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = [for name in tableNames: {
  parent: tables
  name: name
  properties: {}
}]
resource blobs 'Microsoft.Storage/storageAccounts/blobServices@2024-01-01' = {
  parent: storage
  name: 'default'
  properties: {}
}
resource payloads 'Microsoft.Storage/storageAccounts/blobServices/containers@2024-01-01' = {
  parent: blobs
  name: 'dashboard-fixture'
  properties: { publicAccess: 'None' }
}
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: 'imdashfx-${nonce}'
  location: resourceGroup().location
  tags: {
    purpose: 'intelliman-fictional-dashboard-fixture'
    environment: 'TEST'
    nonce: nonce
  }
}
resource tableGrants 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (name,index) in tableNames: {
  name: guid(fixtureTables[index].id,identity.id,tableContributor)
  scope: fixtureTables[index]
  properties: {
    roleDefinitionId: tableContributor
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}]
resource blobGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(payloads.id,identity.id,blobContributor)
  scope: payloads
  properties: {
    roleDefinitionId: blobContributor
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

output fixture object = {
  environment: 'TEST'
  account: storage.name
  identityId: identity.id
  identityClientId: identity.properties.clientId
  tables: tableNames
  container: payloads.name
  mode: 'isolated-fictional-dashboard-once'
  maximumRunSeconds: 240
  appIngress: false
  providerEnabled: false
}
