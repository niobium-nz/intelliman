// Source-only IM-117 fixture. Deploy ONLY in a separately authorized bounded
// next-hour TEST proof, outside the current 00-15 cron interval.
targetScope = 'resourceGroup'
@minLength(16)
@maxLength(16)
param nonce string
@description('Exact single upcoming UTC start yyyy-MM-ddTHH:00:00Z; independently validate before any deployment.')
param windowStartUtc string
var name = 'im117-${nonce}'
var location = 'westus2'
var purpose = 'im117-cron-fixture'
var tableName = 'Im117Pub${nonce}'
var sourceRevision = '5a442cf652ed6510fdeaaf47af30f8a9e2ddcd08'
var frameworkRevision = '91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4'
var sdkImage = 'mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17'
var startup = loadTextContent('startup.sh')
var inventory = loadTextContent('packages.sha256')
var restore = loadTextContent('restore.sh')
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
resource bus 'Microsoft.ServiceBus/namespaces@2024-01-01' existing = {
  name: 'intelliman-sb-test'
}
resource queue 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' = {
  parent: bus
  name: name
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
resource table 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: tableName
  properties: {}
}
resource container 'Microsoft.Storage/storageAccounts/blobServices/containers@2024-01-01' = {
  parent: blobs
  name: name
  properties: { publicAccess: 'None' }
}
resource seed 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: '${name}-seed'
  location: location
  tags: { purpose: purpose, trial: nonce }
}
resource recovery 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: '${name}-worker'
  location: location
  tags: { purpose: purpose, trial: nonce }
}
var senderRole = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','69a216fc-b8fb-44d8-bc22-1f3c2cd27a39')
var receiverRole = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0')
var tableRole = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
var blobRole = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','ba92f5b4-2d11-453d-a403-e96b0029c9fe')
resource seedTable 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(table.id,seed.id,tableRole)
  scope: table
  properties: { roleDefinitionId: tableRole, principalId: seed.properties.principalId, principalType: 'ServicePrincipal' }
}
resource seedBlob 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(container.id,seed.id,blobRole)
  scope: container
  properties: { roleDefinitionId: blobRole, principalId: seed.properties.principalId, principalType: 'ServicePrincipal' }
}
resource workTable 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(table.id,recovery.id,tableRole)
  scope: table
  properties: { roleDefinitionId: tableRole, principalId: recovery.properties.principalId, principalType: 'ServicePrincipal' }
}
resource workBlob 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(container.id,recovery.id,blobRole)
  scope: container
  properties: { roleDefinitionId: blobRole, principalId: recovery.properties.principalId, principalType: 'ServicePrincipal' }
}
resource workSender 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(queue.id,recovery.id,senderRole)
  scope: queue
  properties: { roleDefinitionId: senderRole, principalId: recovery.properties.principalId, principalType: 'ServicePrincipal' }
}
resource workReceiver 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(queue.id,recovery.id,receiverRole)
  scope: queue
  properties: { roleDefinitionId: receiverRole, principalId: recovery.properties.principalId, principalType: 'ServicePrincipal' }
}
var manifest = {
  subscriptionId: subscription().subscriptionId
  tenantId: subscription().tenantId
  nonce: nonce
  queueResourceId: queue.id
  publicationTable: table.name
  container: container.name
  windowStartUtc: windowStartUtc
  seed: { clientId: seed.properties.clientId, principalId: seed.properties.principalId }
  recovery: { clientId: recovery.properties.clientId, principalId: recovery.properties.principalId }
  daprBinary: '/tmp/im117/bin/daprd'
  daprBinarySha256: 'a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35'
}
resource seedJob 'Microsoft.App/jobs@2025-07-01' = {
  name: '${name}-seed'
  location: location
  tags: { purpose: purpose, trial: nonce }
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${seed.id}': {} }
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 450
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      identitySettings: [{ identity: seed.id, lifecycle: 'Main' }]
    }
    template: {
      containers: [{
        name: 'seed'
        image: sdkImage
        command: ['/bin/bash','-c']
        args: [startup,'im117-fixture',string(manifest),inventory,sourceRevision,frameworkRevision,restore,'--seed',windowStartUtc]
        resources: { cpu: json('1.0'), memory: '2Gi' }
      }]
    }
  }
  dependsOn: [seedTable,seedBlob]
}
resource app 'Microsoft.App/containerApps@2025-07-01' = {
  name: name
  location: location
  tags: { purpose: purpose, trial: nonce }
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${recovery.id}': {} }
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: null
      dapr: null
    }
    template: {
      terminationGracePeriodSeconds: 30
      containers: [{
        name: 'proof'
        image: sdkImage
        command: ['/bin/bash','-c']
        args: [startup,'im117-fixture',string(manifest),inventory,sourceRevision,frameworkRevision,restore,'--run',windowStartUtc]
        resources: { cpu: json('1.0'), memory: '2Gi' }
      }]
      scale: {
        minReplicas: 0
        maxReplicas: 1
        pollingInterval: 30
        cooldownPeriod: 300
        rules: [
          {
            name: 'queue'
            custom: {
              type: 'azure-servicebus'
              identity: recovery.id
              metadata: {
                namespace: bus.name
                queueName: queue.name
                messageCount: '1'
              }
            }
          }
          {
            name: 'publication-recovery'
            custom: {
              type: 'cron'
              metadata: {
                timezone: 'Etc/UTC'
                start: '0 * * * *'
                end: '15 * * * *'
                desiredReplicas: '1'
              }
            }
          }
        ]
      }
    }
  }
  dependsOn: [workTable,workBlob,workSender,workReceiver]
}
output cleanupIds array = [app.id,seedJob.id,seedTable.id,seedBlob.id,workTable.id,workBlob.id,workSender.id,workReceiver.id,seed.id,recovery.id,queue.id,table.id,container.id]
