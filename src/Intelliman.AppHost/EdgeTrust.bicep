// IM-111 (#17, #185). Offline definition for the two existing Edge identities.
// Separate protected inventory and a create-only Incremental preview are required
// before any future use. A false condition never establishes safe ownership.
targetScope = 'resourceGroup'

param provision bool = false

@minLength(1)
@maxLength(180)
param owningResourceGroupId string

@minLength(1)
@maxLength(50)
param owningResourceGroupLocation string

// Match the existing pair in the owning group. Neither label changes policy.
@allowed(['test', 'prod'])
param identityNamespace string

// Same private pair as the Edge projection. Validate with expected_trust before use.
@secure()
param bindings object

var owningGroup = resourceGroup().id == owningResourceGroupId && resourceGroup().location == owningResourceGroupLocation
var owningNamespace = toLower(resourceGroup().name) == 'rg-intelliman-${identityNamespace}'
var enabled = provision && owningGroup && owningNamespace && bindings.storage.subject != bindings.publisher.subject

resource storage 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-storage-${identityNamespace}-identity'
}

resource storageBinding 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2024-11-30' = if (enabled) {
  parent: storage
  name: 'intelliman-edge-storage-${identityNamespace}'
  properties: {
    audiences: [
      'api://AzureADTokenExchange'
    ]
    issuer: bindings.storage.issuer
    subject: bindings.storage.subject
  }
}

resource publisher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-publisher-${identityNamespace}-identity'
}

resource publisherBinding 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2024-11-30' = if (enabled) {
  parent: publisher
  name: 'intelliman-edge-publisher-${identityNamespace}'
  properties: {
    audiences: [
      'api://AzureADTokenExchange'
    ]
    issuer: bindings.publisher.issuer
    subject: bindings.publisher.subject
  }
}
