// IM-102 #8. One dedicated TEST app. HTTPS to the read-only C# observer only.
@secure()
param operatorId string
@secure()
param clientId string
@secure()
param wahaKey string

var location = 'westus2'
var purpose = 'intelliman-im102-sender'
var script = loadTextContent('sender.cjs')
// Protected main 94d6b0c, verified anonymous Docker Hub pull in 49805658269.
var server = 'docker.io/niobiumnz/intelliman@sha256:9e75e1f1be345ee9158ae3df3867376d91ba4d8b749eb2d0c9076facb2f00f82'
var vendor = 'docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf'
var appName = 'intelliman-sender-test'
var host = '${appName}.${environment.properties.defaultDomain}'

resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: 'intelliman-aca-test'
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-dispatcher-test-identity'
}

// Isolate the SMB account key from both application data and disposable experiments.
resource files 'Microsoft.Storage/storageAccounts@2024-01-01' = {
  name: 'intellimansendtest'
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
  name: 'sender'
  properties: {
    enabledProtocols: 'SMB'
    shareQuota: 1
    accessTier: 'TransactionOptimized'
  }
}

resource mount 'Microsoft.App/managedEnvironments/storages@2025-07-01' = {
  parent: environment
  name: 'im102-sender'
  properties: {
    azureFile: {
      accessMode: 'ReadWrite'
      accountName: files.name
      accountKey: files.listKeys().keys[0].value
      shareName: share.name
    }
  }
}

resource sender 'Microsoft.App/containerApps@2025-07-01' = {
  name: appName
  location: location
  tags: {
    purpose: purpose
  }
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${identity.id}': {}
    }
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        allowInsecure: false
        targetPort: 8080
        transport: 'auto'
        traffic: [
          {
            latestRevision: true
            weight: 100
          }
        ]
      }
      secrets: [
        {
          name: 'operator'
          value: operatorId
        }
        {
          name: 'client'
          value: clientId
        }
        {
          name: 'observer'
          value: wahaKey
        }
      ]
    }
    template: {
      terminationGracePeriodSeconds: 30
      scale: {
        minReplicas: 0
        maxReplicas: 1
      }
      volumes: [
        {
          name: 'sender'
          storageType: 'AzureFile'
          storageName: mount.name
        }
      ]
      containers: [
        {
          name: 'dispatcher'
          image: server
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: [
            {
              name: 'AllowedHosts'
              value: 'localhost;127.0.0.1;${host}'
            }
            {
              name: 'Intelliman__Environment'
              value: 'TEST'
            }
            {
              name: 'Intelliman__Role'
              value: 'Dispatcher'
            }
            {
              name: 'Intelliman__SenderSignIn__Enabled'
              value: 'true'
            }
            {
              name: 'Intelliman__SenderSignIn__ChooseDestination'
              value: 'true'
            }
            {
              name: 'Intelliman__SenderSignIn__Host'
              value: host
            }
            {
              name: 'Intelliman__SenderSignIn__TenantId'
              value: tenant().tenantId
            }
            {
              name: 'Intelliman__SenderSignIn__ManagedIdentityClientId'
              value: identity.properties.clientId
            }
            {
              name: 'Intelliman__SenderSignIn__OperatorId'
              secretRef: 'operator'
            }
            {
              name: 'Intelliman__SenderSignIn__ClientId'
              secretRef: 'client'
            }
            {
              name: 'Intelliman__SenderSignIn__WahaKey'
              secretRef: 'observer'
            }
          ]
        }
        {
          name: 'supervisor'
          image: vendor
          command: ['/usr/local/bin/node']
          args: [
            '--eval'
            script
          ]
          env: [
            {
              name: 'INTELLIMAN_OBSERVER'
              secretRef: 'observer'
            }
          ]
          resources: {
            cpu: 1
            memory: '2Gi'
          }
          volumeMounts: [
            {
              volumeName: 'sender'
              mountPath: '/mnt/sender'
            }
          ]
        }
      ]
    }
  }
}
