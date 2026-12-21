// IM-111 (#17). Public metadata only. Never expose application storage or a private key.
param provision bool = false

var enabled = provision && toLower(resourceGroup().name) == 'rg-intelliman-test' && resourceGroup().location == 'westus2'
var accountName = 'imtedgeoidc${uniqueString(resourceGroup().id)}'

resource metadata 'Microsoft.Storage/storageAccounts@2023-05-01' = if (enabled) {
  name: accountName
  location: 'westus2'
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS'
  }
  tags: {
    purpose: 'intelliman-test-public-issuer-only'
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
  name: 'intelliman-edge-test'
  properties: {
    // Anonymous GET of a known document is needed for Entra discovery, not listing or writing.
    publicAccess: 'Blob'
  }
}
