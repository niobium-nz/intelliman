// IM-111 (#17, #185). Offline model for the dedicated public discovery documents.
// Future use requires an independently verified, create-only Incremental plan.
// A false condition is never a stop, rollback, or proof of ownership.
targetScope = 'resourceGroup'

param provision bool = false

@minLength(1)
@maxLength(180)
param owningResourceGroupId string

@minLength(1)
@maxLength(50)
param owningResourceGroupLocation string

// The existing Edge issuer paths admit these two isolated namespaces.
// This is naming metadata only. Neither namespace selects a different policy.
@allowed([
  'test'
  'prod'
])
param issuerNamespace string

var enabled = provision && resourceGroup().id == owningResourceGroupId && resourceGroup().location == owningResourceGroupLocation
// Preserve the dedicated account formula. Never accept a caller-selected storage account.
var accountName = 'im${take(issuerNamespace, 1)}edgeoidc${uniqueString(resourceGroup().id)}'

resource metadata 'Microsoft.Storage/storageAccounts@2023-05-01' = if (enabled) {
  name: accountName
  location: owningResourceGroupLocation
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS'
  }
  tags: {
    purpose: 'intelliman-${issuerNamespace}-public-issuer-only'
  }
  properties: {
    supportsHttpsTrafficOnly: true
    minimumTlsVersion: 'TLS1_2'
    allowSharedKeyAccess: false
    defaultToOAuthAuthentication: true
    allowBlobPublicAccess: true
    allowCrossTenantReplication: false
    publicNetworkAccess: 'Enabled'
  }
}

resource service 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' existing = {
  parent: metadata
  name: 'default'
}

resource publicDocuments 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = if (enabled) {
  parent: service
  name: 'intelliman-edge-${issuerNamespace}'
  properties: {
    // Anonymous reads of known public documents only. No anonymous listing or writing.
    publicAccess: 'Blob'
  }
}
