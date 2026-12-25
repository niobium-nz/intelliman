// Separate private same-stage handoff container, no account, source or runtime.
// Native Edge only needs read access to projected settings; the protected
// deployer publishes them after verifying the selected prepared revision.
@allowed(['test','prod'])
param stage string
@minLength(36)
@maxLength(36)
param deploymentObjectId string

var storageName = 'intellimanstd${stage}'
var reader = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1')
var writer = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'ba92f5b4-2d11-453d-a403-e96b0029c9fe')

resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: storageName
}

resource blob 'Microsoft.Storage/storageAccounts/blobServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}

resource handoff 'Microsoft.Storage/storageAccounts/blobServices/containers@2024-01-01' = {
  parent: blob
  name: 'routing-edge-handoffs'
  properties: {
    publicAccess: 'None'
  }
}

resource edge 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-storage-${stage}-identity'
}

resource edgeReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(handoff.id, edge.id, reader)
  scope: handoff
  properties: {
    principalId: edge.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: reader
  }
}

resource deploymentWriter 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(handoff.id, deploymentObjectId, writer)
  scope: handoff
  properties: {
    principalId: deploymentObjectId
    principalType: 'ServicePrincipal'
    roleDefinitionId: writer
  }
}

// Native mailbox receipts are a separate container so the existing Edge
// storage identity can acknowledge only here; it never needs write access to
// the deployment's private handoff/request container for normal operation.
resource receipts 'Microsoft.Storage/storageAccounts/blobServices/containers@2024-01-01' = {
  parent: blob
  name: 'edge-control-receipts'
  properties: {
    publicAccess: 'None'
  }
}

resource edgeReceiptWriter 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(receipts.id, edge.id, writer)
  scope: receipts
  properties: {
    principalId: edge.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: writer
  }
}

resource deploymentReceiptReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(receipts.id, deploymentObjectId, reader)
  scope: receipts
  properties: {
    principalId: deploymentObjectId
    principalType: 'ServicePrincipal'
    roleDefinitionId: reader
  }
}
