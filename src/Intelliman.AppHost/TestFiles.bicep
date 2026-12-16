// IM-102 #8. No linked accounts, service identities, ingress, queues or WAHA server.
// One new namespace per deployment. Only synthetic files may be written to this account.
param trial string = newGuid()

var probe = loadTextContent('waha-auth.cjs')
var phases = [
  'seed'
  'update'
  'verify'
  'owner'
  'peer'
]
var location = 'westus2'
var purpose = 'intelliman-im102-synthetic'
var image = 'docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf'

resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: 'intelliman-aca-test'
}

// Never enable shared-key access on the application media account.
resource files 'Microsoft.Storage/storageAccounts@2024-01-01' = {
  name: 'intellimanpocfilestest'
  location: location
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS'
  }
  tags: {
    purpose: purpose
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

resource share 'Microsoft.Storage/storageAccounts/fileServices/shares@2024-01-01' = {
  parent: service
  name: 'synthetic'
  properties: {
    enabledProtocols: 'SMB'
    shareQuota: 1
    accessTier: 'TransactionOptimized'
  }
}

resource mount 'Microsoft.App/managedEnvironments/storages@2025-07-01' = {
  parent: environment
  name: 'im102-synthetic'
  properties: {
    azureFile: {
      accessMode: 'ReadWrite'
      accountName: files.name
      accountKey: files.listKeys().keys[0].value
      shareName: share.name
    }
  }
}

// Fixed commands. Manual starts need no execution overrides or job credentials.
resource jobs 'Microsoft.App/jobs@2025-07-01' = [for phase in phases: {
  name: 'intelliman-files-${phase}-test'
  location: location
  tags: {
    purpose: purpose
    trial: trial
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 360
      replicaRetryLimit: 0
      manualTriggerConfig: {
        parallelism: 1
        replicaCompletionCount: 1
      }
    }
    template: {
      volumes: [
        {
          name: 'synthetic'
          storageType: 'AzureFile'
          storageName: mount.name
        }
      ]
      containers: [
        {
          name: 'probe'
          image: image
          command: ['/usr/local/bin/node']
          args: [
            '--eval'
            probe
          ]
          env: [
            {
              name: 'INTELLIMAN_FILES_PHASE'
              value: phase
            }
            {
              name: 'INTELLIMAN_STORAGE_FIXTURE'
              value: trial
            }
          ]
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          volumeMounts: [
            {
              volumeName: 'synthetic'
              mountPath: '/mnt/synthetic'
            }
          ]
        }
      ]
    }
  }
}]
