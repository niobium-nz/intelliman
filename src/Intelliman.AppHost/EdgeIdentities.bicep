// IM-111 (#17). Identity creation is independent of issuer trust and data-plane grants.
resource storage 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: 'intelliman-edge-storage-__STAGE__-identity'
  location: 'westus2'
  tags: {
    purpose: 'intelliman-edge-storage-__STAGE__'
  }
}

resource publisher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: 'intelliman-edge-publisher-__STAGE__-identity'
  location: 'westus2'
  tags: {
    purpose: 'intelliman-edge-publisher-__STAGE__'
  }
}
