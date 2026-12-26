// Common private hosting foundation; the protected owner supplies all names.
// Export/compile offline. All five resources are disabled by default.
targetScope = 'resourceGroup'
param provision bool = false
@minLength(1)
@maxLength(50)
param location string
@minLength(1)
@maxLength(60)
param managedEnvironmentName string
@minLength(3)
@maxLength(128)
param dispatcherIdentityName string
@minLength(3)
@maxLength(24)
param senderStorageAccountName string
@minLength(3)
@maxLength(63)
param senderShareName string
@minLength(1)
@maxLength(80)
param senderMountName string

resource environment 'Microsoft.App/managedEnvironments@2025-07-01' = if (provision) {
  name: managedEnvironmentName
  location: location
  properties: {
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
    appLogsConfiguration: {}
  }
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = if (provision) {
  name: dispatcherIdentityName
  location: location
}

// The key belongs only to this dedicated sender Files account, not application storage.
resource files 'Microsoft.Storage/storageAccounts@2024-01-01' = if (provision) {
  name: senderStorageAccountName
  location: location
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS'
  }
  tags: {
    purpose: 'intelliman-direct-sender'
  }
  properties: {
    allowSharedKeyAccess: true
    allowBlobPublicAccess: false
    allowCrossTenantReplication: false
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
  }
}

resource service 'Microsoft.Storage/storageAccounts/fileServices@2024-01-01' existing = {
  parent: files
  name: 'default'
}

resource share 'Microsoft.Storage/storageAccounts/fileServices/shares@2024-01-01' = if (provision) {
  parent: service
  name: senderShareName
  properties: {
    enabledProtocols: 'SMB'
    shareQuota: 1
    accessTier: 'TransactionOptimized'
  }
}

resource mount 'Microsoft.App/managedEnvironments/storages@2025-07-01' = if (provision) {
  parent: environment
  name: senderMountName
  properties: {
    azureFile: {
      accessMode: 'ReadWrite'
      accountName: files.name
      // The dedicated Files account and mount share this condition. No key output.
      accountKey: provision ? files!.listKeys().keys[0].value : ''
      shareName: share.name
    }
  }
}
