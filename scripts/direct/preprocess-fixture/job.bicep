// Disposable fictional #26 fixture only; no existing queue/table/provider changes.
targetScope = 'resourceGroup'
@minLength(16)
@maxLength(16)
param nonce string
var fixture = 'im126-${nonce}'
var location = 'westus2'
var purpose = 'im126-preprocess-fixture'
var sourceRevision = '98a56b0ebbae2a4775deabe4314bb3c6357fb493'
var frameworkRevision = '97a5384e5ebee254d0b79418cc7a8bad0aa54234'
var aiRevision = '76fd9c55d0b32d8dc4a0f589310abf05c70b8b16'
var sdkImage = 'mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17'
var startup = loadTextContent('job-start.sh')
resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: 'intelliman-aca-test'
}
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstdtest'
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = { parent: storage, name: 'default' }
resource blobs 'Microsoft.Storage/storageAccounts/blobServices@2024-01-01' existing = { parent: storage, name: 'default' }
resource bus 'Microsoft.ServiceBus/namespaces@2024-01-01' = {
  name: fixture
  location: location
  tags: { purpose: purpose, trial: nonce }
  sku: { name: 'Basic', tier: 'Basic' }
  properties: { disableLocalAuth: true, minimumTlsVersion: '1.2', publicNetworkAccess: 'Enabled' }
}
resource inputQueue 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' = {
  parent: bus
  name: 'preprocesspostcommand'
  properties: { status: 'Active', defaultMessageTimeToLive: 'PT30M', maxDeliveryCount: 3, lockDuration: 'PT1M', deadLetteringOnMessageExpiration: false, enablePartitioning: false, requiresSession: false, requiresDuplicateDetection: false, maxSizeInMegabytes: 1024 }
}
resource outputQueue 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' = {
  parent: bus
  name: 'dispatchpostcommand'
  properties: { status: 'Active', defaultMessageTimeToLive: 'PT30M', maxDeliveryCount: 3, lockDuration: 'PT1M', deadLetteringOnMessageExpiration: false, enablePartitioning: false, requiresSession: false, requiresDuplicateDetection: false, maxSizeInMegabytes: 1024 }
}
resource inputTable 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = { parent: tables, name: 'Im126Input${nonce}', properties: {} }
resource resultTable 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = { parent: tables, name: 'Im126Result${nonce}', properties: {} }
resource dispatchTable 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = { parent: tables, name: 'Im126Dispatch${nonce}', properties: {} }
resource container 'Microsoft.Storage/storageAccounts/blobServices/containers@2024-01-01' = { parent: blobs, name: fixture, properties: { publicAccess: 'None' } }
resource edge 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = { name: '${fixture}-edge', location: location, tags: { purpose: purpose, trial: nonce } }
resource worker 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = { name: '${fixture}-worker', location: location, tags: { purpose: purpose, trial: nonce } }
resource dispatcher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = { name: '${fixture}-dispatcher', location: location, tags: { purpose: purpose, trial: nonce } }
var queueSender = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','69a216fc-b8fb-44d8-bc22-1f3c2cd27a39')
var queueReceiver = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0')
var tableContributor = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
var tableReader = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','76199698-9eea-4c19-bc75-cec21354c6b6')
var blobContributor = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','ba92f5b4-2d11-453d-a403-e96b0029c9fe')
var blobReader = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','2a2b9908-6ea1-4ae2-8e65-a410df84e7d1')
resource edgeInputQueueGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(inputQueue.id,edge.id,queueSender)
  scope: inputQueue
  properties: { roleDefinitionId: queueSender, principalId: edge.properties.principalId, principalType: 'ServicePrincipal' }
}
resource edgeInputTableGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(inputTable.id,edge.id,tableContributor)
  scope: inputTable
  properties: { roleDefinitionId: tableContributor, principalId: edge.properties.principalId, principalType: 'ServicePrincipal' }
}
resource edgeContainerGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(container.id,edge.id,blobContributor)
  scope: container
  properties: { roleDefinitionId: blobContributor, principalId: edge.properties.principalId, principalType: 'ServicePrincipal' }
}
resource workerInputQueueGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(inputQueue.id,worker.id,queueReceiver)
  scope: inputQueue
  properties: { roleDefinitionId: queueReceiver, principalId: worker.properties.principalId, principalType: 'ServicePrincipal' }
}
resource workerOutputQueueGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(outputQueue.id,worker.id,queueSender)
  scope: outputQueue
  properties: { roleDefinitionId: queueSender, principalId: worker.properties.principalId, principalType: 'ServicePrincipal' }
}
resource workerInputTableGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(inputTable.id,worker.id,tableContributor)
  scope: inputTable
  properties: { roleDefinitionId: tableContributor, principalId: worker.properties.principalId, principalType: 'ServicePrincipal' }
}
resource workerResultTableGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(resultTable.id,worker.id,tableContributor)
  scope: resultTable
  properties: { roleDefinitionId: tableContributor, principalId: worker.properties.principalId, principalType: 'ServicePrincipal' }
}
resource workerDispatchTableGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(dispatchTable.id,worker.id,tableContributor)
  scope: dispatchTable
  properties: { roleDefinitionId: tableContributor, principalId: worker.properties.principalId, principalType: 'ServicePrincipal' }
}
resource workerContainerGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(container.id,worker.id,blobContributor)
  scope: container
  properties: { roleDefinitionId: blobContributor, principalId: worker.properties.principalId, principalType: 'ServicePrincipal' }
}
resource dispatcherOutputQueueGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(outputQueue.id,dispatcher.id,queueReceiver)
  scope: outputQueue
  properties: { roleDefinitionId: queueReceiver, principalId: dispatcher.properties.principalId, principalType: 'ServicePrincipal' }
}
resource dispatcherInputTableGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(inputTable.id,dispatcher.id,tableReader)
  scope: inputTable
  properties: { roleDefinitionId: tableReader, principalId: dispatcher.properties.principalId, principalType: 'ServicePrincipal' }
}
resource dispatcherResultTableGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(resultTable.id,dispatcher.id,tableReader)
  scope: resultTable
  properties: { roleDefinitionId: tableReader, principalId: dispatcher.properties.principalId, principalType: 'ServicePrincipal' }
}
resource dispatcherDispatchTableGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(dispatchTable.id,dispatcher.id,tableReader)
  scope: dispatchTable
  properties: { roleDefinitionId: tableReader, principalId: dispatcher.properties.principalId, principalType: 'ServicePrincipal' }
}
resource dispatcherContainerGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(container.id,dispatcher.id,blobReader)
  scope: container
  properties: { roleDefinitionId: blobReader, principalId: dispatcher.properties.principalId, principalType: 'ServicePrincipal' }
}
var manifest = {
  tenantId: subscription().tenantId
  subscriptionId: subscription().subscriptionId
  nonce: nonce
  namespaceResourceId: bus.id
  inputQueueResourceId: inputQueue.id
  outputQueueResourceId: outputQueue.id
  container: container.name
  inputTable: inputTable.name
  resultTable: resultTable.name
  dispatchTable: dispatchTable.name
  edge: { clientId: edge.properties.clientId, principalId: edge.properties.principalId }
  worker: { clientId: worker.properties.clientId, principalId: worker.properties.principalId }
  dispatcher: { clientId: dispatcher.properties.clientId, principalId: dispatcher.properties.principalId }
  daprBinary: '/tmp/im126/bin/daprd'
  daprBinarySha256: 'a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35'
}
resource job 'Microsoft.App/jobs@2025-07-01' = {
  name: fixture
  location: location
  tags: { purpose: purpose, trial: nonce }
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${edge.id}': {}, '${worker.id}': {}, '${dispatcher.id}': {} } }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 1200
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      identitySettings: [
        { identity: edge.id, lifecycle: 'Main' }
        { identity: worker.id, lifecycle: 'Main' }
        { identity: dispatcher.id, lifecycle: 'Main' }
      ]
    }
    template: {
      containers: [{
        name: 'proof'
        image: sdkImage
        command: ['/bin/bash','-c']
        args: [startup,'im126-fixture',string(manifest),sourceRevision,frameworkRevision,aiRevision]
        resources: { cpu: json('2.0'), memory: '4Gi' }
      }]
    }
  }
  dependsOn: [
    edgeInputQueueGrant
    edgeInputTableGrant
    edgeContainerGrant
    workerInputQueueGrant
    workerOutputQueueGrant
    workerInputTableGrant
    workerResultTableGrant
    workerDispatchTableGrant
    workerContainerGrant
    dispatcherOutputQueueGrant
    dispatcherInputTableGrant
    dispatcherResultTableGrant
    dispatcherDispatchTableGrant
    dispatcherContainerGrant
  ]
}
output cleanupIds object = {
  job: job.id
  namespace: bus.id
  queues: [inputQueue.id,outputQueue.id]
  tables: [inputTable.id,resultTable.id,dispatchTable.id]
  container: container.id
  identities: [edge.id,worker.id,dispatcher.id]
  grants: [
    edgeInputQueueGrant.id
    edgeInputTableGrant.id
    edgeContainerGrant.id
    workerInputQueueGrant.id
    workerOutputQueueGrant.id
    workerInputTableGrant.id
    workerResultTableGrant.id
    workerDispatchTableGrant.id
    workerContainerGrant.id
    dispatcherOutputQueueGrant.id
    dispatcherInputTableGrant.id
    dispatcherResultTableGrant.id
    dispatcherDispatchTableGrant.id
    dispatcherContainerGrant.id
  ]
}
