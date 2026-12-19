// IM-111 (#17). Isolated production prerequisites for the private Direct worker.
// Export and compile offline. All five resources are disabled by default.
param provision bool = false

var location = 'westus2'

resource environment 'Microsoft.App/managedEnvironments@2025-07-01' = if (provision) {
  name: 'intelliman-aca-prod'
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
  name: 'intelliman-dispatcher-prod-identity'
  location: location
}

// The SMB key belongs only to this dedicated sender account.
resource files 'Microsoft.Storage/storageAccounts@2024-01-01' = if (provision) {
  name: 'intellimansendprod'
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
  name: 'sender'
  properties: {
    enabledProtocols: 'SMB'
    shareQuota: 1
    accessTier: 'TransactionOptimized'
  }
}

resource mount 'Microsoft.App/managedEnvironments/storages@2025-07-01' = if (provision) {
  parent: environment
  name: '__SENDER_MOUNT__'
  properties: {
    azureFile: {
      accessMode: 'ReadWrite'
      accountName: files.name
      // The account and mount have this same condition. Keep listKeys inside the true branch.
      accountKey: provision ? files!.listKeys().keys[0].value : ''
      shareName: share.name
    }
  }
}
