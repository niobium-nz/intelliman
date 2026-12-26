// Canonical onboarding catalog model. All target names are supplied by the
// owning deployment from its protected environment configuration.
// Compile offline only; provisioning would create one table and its exact
// table-scoped grant to an existing identity. Default is inert for source export.
// Future separately approved deployment must be Incremental only; never treat
// false/mismatched conditions as a stop, deletion, rollback or qualified plan.
targetScope = 'resourceGroup'

param provision bool = false

@minLength(1)
@maxLength(90)
param owningResourceGroupName string

@minLength(1)
@maxLength(50)
param owningResourceGroupLocation string

@minLength(3)
@maxLength(24)
param storageAccountName string

@minLength(3)
@maxLength(128)
param onboardingIdentityName string

@allowed([
  'reader'
  'sender'
])
param workload string

var enabled = provision && resourceGroup().name == owningResourceGroupName && resourceGroup().location == owningResourceGroupLocation
var tableName = workload == 'reader' ? 'WhatsAppReaderOnboarding' : 'WhatsAppSenderOnboarding'
var contributor = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')

resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: storageAccountName
}

resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}

resource catalog 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = if (enabled) {
  parent: tables
  name: tableName
}

resource onboardingIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: onboardingIdentityName
}

resource catalogGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (enabled) {
  name: guid(catalog.id, onboardingIdentity.id, contributor)
  scope: catalog
  properties: {
    roleDefinitionId: contributor
    principalId: onboardingIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}
