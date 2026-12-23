// IM-111 (#17). Operator-only PROD export. Supply both approved bindings together.
param provision bool = false

var enabled = provision && toLower(resourceGroup().name) == 'rg-intelliman-prod' && resourceGroup().location == 'westus2'

@secure()
param bindings object = {}

resource storage 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-storage-prod-identity'
}

resource storageBinding 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2024-11-30' = if (enabled) {
  parent: storage
  name: 'intelliman-edge-storage-prod'
  properties: {
    audiences: [
      'api://AzureADTokenExchange'
    ]
    issuer: bindings.storage.issuer
    subject: bindings.storage.subject
  }
}

resource publisher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-publisher-prod-identity'
}

resource publisherBinding 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2024-11-30' = if (enabled) {
  parent: publisher
  name: 'intelliman-edge-publisher-prod'
  properties: {
    audiences: [
      'api://AzureADTokenExchange'
    ]
    issuer: bindings.publisher.issuer
    subject: bindings.publisher.subject
  }
}
