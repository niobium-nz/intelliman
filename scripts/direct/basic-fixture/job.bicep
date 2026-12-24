// IM-116 Phase A sandbox only. Does not start a job or modify existing applications.
targetScope = 'resourceGroup'

@minLength(16)
@maxLength(16)
param nonce string

var fixture = 'im116-${nonce}'
var location = 'westus2'
var purpose = 'im116-basic-fixture'
var binaryHash = 'a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35'
var sourceRevision = '8f3812fa323491b0b1101065893eec291c643ea9'
var frameworkRevision = '91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4'
var sdkImage = 'mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17'
var startup = loadTextContent('job-start.sh')
var inventory = loadTextContent('packages.sha256')
var restoreBuild = loadTextContent('job-restore.sh')

resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: 'intelliman-aca-test'
}
resource bus 'Microsoft.ServiceBus/namespaces@2024-01-01' existing = {
  name: 'intelliman-sb-test'
}
resource queue 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' = {
  parent: bus
  name: fixture
  properties: {
    status: 'Active'
    defaultMessageTimeToLive: 'PT30M'
    maxDeliveryCount: 3
    lockDuration: 'PT30S'
    deadLetteringOnMessageExpiration: false
    enablePartitioning: false
    requiresSession: false
    requiresDuplicateDetection: false
    maxSizeInMegabytes: 1024
  }
}
resource publisher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: '${fixture}-pub'
  location: location
  tags: { purpose: purpose, trial: nonce }
}
resource receiver 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: '${fixture}-recv'
  location: location
  tags: { purpose: purpose, trial: nonce }
}
var senderRole = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','69a216fc-b8fb-44d8-bc22-1f3c2cd27a39')
var receiverRole = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0')
resource senderGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(queue.id,publisher.id,senderRole)
  scope: queue
  properties: {
    roleDefinitionId: senderRole
    principalId: publisher.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource receiverGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(queue.id,receiver.id,receiverRole)
  scope: queue
  properties: {
    roleDefinitionId: receiverRole
    principalId: receiver.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
var manifest = {
  tenantId: subscription().tenantId
  subscriptionId: subscription().subscriptionId
  queue: queue.name
  queueResourceId: queue.id
  publisher: {
    clientId: publisher.properties.clientId
    principalId: publisher.properties.principalId
  }
  receiver: {
    clientId: receiver.properties.clientId
    principalId: receiver.properties.principalId
  }
  daprBinary: '/tmp/im116/bin/daprd'
  daprBinarySha256: binaryHash
}
resource job 'Microsoft.App/jobs@2025-07-01' = {
  name: fixture
  location: location
  tags: { purpose: purpose, trial: nonce }
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${publisher.id}': {}
      '${receiver.id}': {}
    }
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 600
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      identitySettings: [
        { identity: publisher.id, lifecycle: 'Main' }
        { identity: receiver.id, lifecycle: 'Main' }
      ]
    }
    template: {
      containers: [
        {
          name: 'proof'
          image: sdkImage
          command: ['/bin/bash', '-c']
          args: [
            startup
            'im116-fixture'
            string(manifest)
            inventory
            sourceRevision
            frameworkRevision
            restoreBuild
          ]
          resources: { cpu: json('1.0'), memory: '2Gi' }
        }
      ]
    }
  }
  dependsOn: [senderGrant,receiverGrant]
}
output cleanupIds object = {
  job: job.id
  queue: queue.id
  publisher: publisher.id
  receiver: receiver.id
  senderAssignment: senderGrant.id
  receiverAssignment: receiverGrant.id
}
