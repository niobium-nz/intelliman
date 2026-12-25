// Isolated replay custody fixture model. Creates six resources; never starts execution.
targetScope = 'resourceGroup'
@minLength(16)
@maxLength(16)
param nonce string
var fixture = 'im31replay-${nonce}'
var gateName = 'im31gate${nonce}'
var tableName = 'im31replay${nonce}'
var location = 'westus2'
var purpose = 'im31-replay-custody-fixture'
@minLength(40)
@maxLength(40)
param revision string
@minLength(40)
@maxLength(40)
param tree string
var receipt = loadJsonContent('receipt.json')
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
resource gateTable 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: gateName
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
resource gateGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(gateTable.id,identity.id,role)
  scope: gateTable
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
      replicaTimeout: 900
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      identitySettings: [{ identity: identity.id, lifecycle: 'Main' }]
    }
    template: {
      containers: [{
        name: 'proof'
        image: sdkImage
        command: ['/bin/bash', '-c']
        args: [startup, 'im31replay-fixture', revision, tree, receipt.packages, receipt.locks, receipt.build, receipt.downloader, nonce, identity.properties.clientId]
        resources: { cpu: json('1.0'), memory: '2Gi' }
      }]
    }
  }
  dependsOn: [grant, gateGrant]
}
output cleanupIds object = { job: job.id, table: table.id, identity: identity.id, assignment: grant.id, gateTable: gateTable.id, gateAssignment: gateGrant.id }
