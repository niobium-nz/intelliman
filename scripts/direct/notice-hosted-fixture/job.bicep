// Isolated #24 hosted sender notice fixture model. Creates four resources; never starts execution.
targetScope = 'resourceGroup'
@minLength(16)
@maxLength(16)
param nonce string
var fixture = 'im124h-${nonce}'
var tableName = 'im124h${nonce}'
var location = 'westus2'
var purpose = 'im124h-hosted-session-notice-fixture'
var revision = '877519124673b841866806610d5dc0b76f76b5df'
var sdkImage = 'mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17'
var startup = loadTextContent('job-start.sh')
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
resource table 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: tableName
  properties: {}
}
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: '${fixture}-mi'
  location: location
  tags: { purpose: purpose, trial: nonce }
}
var role = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
resource grant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(table.id,identity.id,role)
  scope: table
  properties: {
    roleDefinitionId: role
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
resource job 'Microsoft.App/jobs@2025-07-01' = {
  name: fixture
  location: location
  tags: { purpose: purpose, trial: nonce }
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 600
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      identitySettings: [{ identity: identity.id, lifecycle: 'Main' }]
    }
    template: {
      containers: [{
        name: 'proof'
        image: sdkImage
        command: ['/bin/bash', '-c']
        args: [startup, 'im124h-fixture', revision, storage.name, nonce, identity.properties.clientId]
        resources: { cpu: json('1.0'), memory: '2Gi' }
      }]
    }
  }
  dependsOn: [grant]
}
output cleanupIds object = { job: job.id, table: table.id, identity: identity.id, assignment: grant.id }
