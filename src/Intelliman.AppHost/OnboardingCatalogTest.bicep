// #171. Opt-in TEST catalog only, with one existing role identity and no runtime changes.
// Keep each role in its own table so Azure applies the boundary without trusting app partition filters.
targetScope = 'resourceGroup'

@allowed([
  'reader'
  'sender'
])
param workload string

var tableName = workload == 'reader' ? 'WhatsAppReaderOnboarding' : 'WhatsAppSenderOnboarding'
var identityName = workload == 'reader' ? 'intelliman-edge-storage-test-identity' : 'intelliman-dispatcher-test-identity'
var contributor = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')

resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstdtest'
}

resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}

resource catalog 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: tableName
}

resource onboardingIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: identityName
}

resource catalogGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(catalog.id, onboardingIdentity.id, contributor)
  scope: catalog
  properties: {
    roleDefinitionId: contributor
    principalId: onboardingIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

output catalogName string = catalog.name
