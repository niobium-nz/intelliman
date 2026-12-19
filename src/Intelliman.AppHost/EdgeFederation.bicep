// IM-111 (#17). Operator-only TEST export. Supply both approved bindings together.
param provision bool = false

@secure()
param bindings object = {}

resource storage 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-storage-test-identity'
}

resource storageBinding 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2024-11-30' = if (provision) {
  parent: storage
  name: 'intelliman-edge-storage-test'
  properties: {
    audiences: [
      'api://AzureADTokenExchange'
    ]
    issuer: bindings.storage.issuer
    subject: bindings.storage.subject
  }
}

resource publisher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-publisher-test-identity'
}

resource publisherBinding 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2024-11-30' = if (provision) {
  parent: publisher
  name: 'intelliman-edge-publisher-test'
  properties: {
    audiences: [
      'api://AzureADTokenExchange'
    ]
    issuer: bindings.publisher.issuer
    subject: bindings.publisher.subject
  }
}
