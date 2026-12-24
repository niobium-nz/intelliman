// Disposable synthetic IM-116 Phase B only; no production or current queue.
targetScope = 'resourceGroup'
@minLength(16)
@maxLength(16)
param nonce string
var fixture = 'im116b-${nonce}'
var location = 'westus2'
var purpose = 'im116b-repair-fixture'
var pubTable = 'Im116bPub${nonce}'
var targetTable = 'Im116bTarget${nonce}'
var repairTable = 'Im116bRepair${nonce}'
var sourceRevision = '6790804c05070c7da7fae2ada3feb44755dbdaf0'
var frameworkRevision = '91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4'
var sdkImage = 'mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17'
var startup = loadTextContent('job-start.sh')
var inventory = loadTextContent('packages.sha256')
var restoreBuild = loadTextContent('job-restore.sh')
resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: 'intelliman-aca-test'
}
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstdtest'
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource blobs 'Microsoft.Storage/storageAccounts/blobServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource bus 'Microsoft.ServiceBus/namespaces@2024-01-01' = {
  name: fixture
  location: location
  tags: { purpose: purpose, trial: nonce }
  sku: { name: 'Basic', tier: 'Basic' }
  properties: {
    disableLocalAuth: true
    minimumTlsVersion: '1.2'
    publicNetworkAccess: 'Enabled'
  }
}
resource queue 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' = {
  parent: bus
  name: 'dispatchpostcommand'
  properties: {
    status: 'Active'
    defaultMessageTimeToLive: 'PT30M'
    maxDeliveryCount: 3
    lockDuration: 'PT1M'
    deadLetteringOnMessageExpiration: false
    enablePartitioning: false
    requiresSession: false
    requiresDuplicateDetection: false
    maxSizeInMegabytes: 1024
  }
}
resource publication 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: pubTable
  properties: {}
}
resource target 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: targetTable
  properties: {}
}
resource repair 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: repairTable
  properties: {}
}
resource container 'Microsoft.Storage/storageAccounts/blobServices/containers@2024-01-01' = {
  parent: blobs
  name: fixture
  properties: { publicAccess: 'None' }
}
resource publisher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: '${fixture}-pub'
  location: location
  tags: { purpose: purpose, trial: nonce }
}
resource worker 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: '${fixture}-worker'
  location: location
  tags: { purpose: purpose, trial: nonce }
}
var senderRole = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','69a216fc-b8fb-44d8-bc22-1f3c2cd27a39')
var receiverRole = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0')
var tableRole = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
var blobRole = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','ba92f5b4-2d11-453d-a403-e96b0029c9fe')
resource senderGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(queue.id,publisher.id,senderRole)
  scope: queue
  properties: { roleDefinitionId: senderRole, principalId: publisher.properties.principalId, principalType: 'ServicePrincipal' }
}
resource receiverGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(queue.id,worker.id,receiverRole)
  scope: queue
  properties: { roleDefinitionId: receiverRole, principalId: worker.properties.principalId, principalType: 'ServicePrincipal' }
}
resource publicationGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(publication.id,worker.id,tableRole)
  scope: publication
  properties: { roleDefinitionId: tableRole, principalId: worker.properties.principalId, principalType: 'ServicePrincipal' }
}
resource targetGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(target.id,worker.id,tableRole)
  scope: target
  properties: { roleDefinitionId: tableRole, principalId: worker.properties.principalId, principalType: 'ServicePrincipal' }
}
resource repairGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(repair.id,worker.id,tableRole)
  scope: repair
  properties: { roleDefinitionId: tableRole, principalId: worker.properties.principalId, principalType: 'ServicePrincipal' }
}
resource blobGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(container.id,worker.id,blobRole)
  scope: container
  properties: { roleDefinitionId: blobRole, principalId: worker.properties.principalId, principalType: 'ServicePrincipal' }
}
var manifest = {
  tenantId: subscription().tenantId
  subscriptionId: subscription().subscriptionId
  nonce: nonce
  namespaceResourceId: bus.id
  queueResourceId: queue.id
  container: container.name
  publicationTable: publication.name
  targetTable: target.name
  repairTable: repair.name
  publisher: { clientId: publisher.properties.clientId, principalId: publisher.properties.principalId }
  worker: { clientId: worker.properties.clientId, principalId: worker.properties.principalId }
  daprBinary: '/tmp/im116b/bin/daprd'
  daprBinarySha256: 'a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35'
}
resource job 'Microsoft.App/jobs@2025-07-01' = {
  name: fixture
  location: location
  tags: { purpose: purpose, trial: nonce }
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${publisher.id}': {}, '${worker.id}': {} }
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 900
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      identitySettings: [
        { identity: publisher.id, lifecycle: 'Main' }
        { identity: worker.id, lifecycle: 'Main' }
      ]
    }
    template: {
      containers: [
        {
          name: 'proof'
          image: sdkImage
          command: ['/bin/bash','-c']
          args: [startup,'im116b-fixture',string(manifest),inventory,sourceRevision,frameworkRevision,restoreBuild]
          resources: { cpu: json('1.0'), memory: '2Gi' }
        }
      ]
    }
  }
  dependsOn: [senderGrant,receiverGrant,publicationGrant,targetGrant,repairGrant,blobGrant]
}
output cleanupIds array = [job.id,senderGrant.id,receiverGrant.id,publicationGrant.id,targetGrant.id,repairGrant.id,blobGrant.id,publisher.id,worker.id,queue.id,bus.id,publication.id,target.id,repair.id,container.id]
