// IM-111. Exported into an environment-specific directory by AppHost.
// The private worker references the reviewed hosting environment and identity.
@secure()
@minLength(64)
@maxLength(64)
param guardKey string

@secure()
@minLength(32)
@maxLength(128)
param operatorKey string

@minLength(64)
@maxLength(64)
param serverDigest string

@minLength(1)
@maxLength(128)
param configurationVersion string

@minLength(1)
param destinationAliases string[]

@secure()
param destinationGroups object

@allowed(['standby', 'operator', 'worker'])
param mode string = 'standby'

var stage = '__STAGE__'
var suffix = toLower(stage)
var location = 'westus2'
var senderName = 'intelliman-sender-${suffix}'
var bus = 'intelliman-sb-${suffix}'
var queue = 'dispatchpostcommand'
var consuming = mode == 'worker'
var script = loadTextContent('direct-guard.cjs')
var vendor = 'docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf'

resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: 'intelliman-aca-${suffix}'
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-dispatcher-${suffix}-identity'
}

resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstd${suffix}'
}

// Reuse the dedicated share and its exact NOWEB subdirectory. No auth storage creation here.
resource files 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimansend${suffix}'
}

resource mount 'Microsoft.App/managedEnvironments/storages@2025-07-01' = {
  parent: environment
  name: 'direct-sender-${suffix}'
  properties: {
    azureFile: {
      accessMode: 'ReadWrite'
      accountName: files.name
      accountKey: files.listKeys().keys[0].value
      shareName: 'sender'
    }
  }
}

resource component 'Microsoft.App/managedEnvironments/daprComponents@2025-07-01' = {
  parent: environment
  name: '${senderName}-bus'
  properties: {
    componentType: 'pubsub.azure.servicebus.queues'
    version: 'v1'
    ignoreErrors: false
    scopes: [senderName]
    metadata: [
      { name: 'namespaceName', value: '${bus}.servicebus.windows.net' }
      { name: 'azureClientId', value: identity.properties.clientId }
      { name: 'disableEntityManagement', value: 'true' }
      { name: 'maxActiveMessages', value: '1' }
      { name: 'maxConcurrentHandlers', value: '1' }
      { name: 'lockRenewalInSec', value: '20' }
      { name: 'handlerTimeoutInSec', value: '60' }
    ]
  }
}

var destinations = [for (alias, index) in destinationAliases: {
  name: 'Intelliman__Destinations__${alias}__GroupId'
  secretRef: 'destination-${index}'
}]

resource sender 'Microsoft.App/containerApps@2025-07-01' = {
  name: senderName
  location: location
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
      ingress: null
      dapr: consuming ? {
        enabled: true
        appId: senderName
        appPort: 8080
        appProtocol: 'http'
      } : null
      secrets: concat([
        { name: 'guard-key', value: guardKey }
        { name: 'operator-key', value: operatorKey }
      ], map(range(0, length(destinationAliases)), index => {
        name: 'destination-${index}'
        value: destinationGroups[destinationAliases[index]]
      }))
    }
    template: {
      terminationGracePeriodSeconds: 30
      scale: {
        minReplicas: mode == 'operator' ? 1 : 0
        maxReplicas: 1
        rules: consuming ? [
          {
            name: 'queue'
            custom: {
              type: 'azure-servicebus'
              identity: identity.id
              metadata: {
                namespace: bus
                queueName: queue
                messageCount: '1'
              }
            }
          }
        ] : []
      }
      volumes: [
        { name: 'sender', storageType: 'AzureFile', storageName: mount.name }
      ]
      containers: [
        {
          name: 'dispatcher'
          image: 'docker.io/niobiumnz/intelliman@sha256:${serverDigest}'
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: [
            { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }
            { name: 'Intelliman__Environment', value: stage }
            { name: 'Intelliman__Role', value: 'Dispatcher' }
            { name: 'Intelliman__Direct__Enabled', value: 'true' }
            { name: 'Intelliman__ConfigurationVersion', value: configurationVersion }
            { name: 'Intelliman__Storage__Media', value: storage.properties.primaryEndpoints.blob }
            { name: 'Intelliman__WhatsApp__AccountAlias', value: 'sender' }
            { name: 'Intelliman__WhatsApp__Runtime__Enabled', value: string(mode != 'standby') }
            { name: 'Intelliman__Dispatch__Enabled', value: string(consuming) }
            { name: 'Intelliman__Dapr__PubSubName', value: component.name }
            { name: 'Intelliman__Dapr__PublisherAppId', value: 'intelliman-edge-${suffix}' }
            { name: 'Intelliman__Dapr__PublisherComponent', value: 'intelliman-edge-queues' }
            { name: 'WHATSAPP_SENDER_GUARD_KEY', secretRef: 'guard-key' }
            { name: 'WHATSAPP_SENDER_OPERATOR_KEY', secretRef: 'operator-key' }
            ...destinations
          ]
        }
        {
          name: 'supervisor'
          image: vendor
          command: ['/usr/local/bin/node']
          args: ['--eval', script]
          env: [
            { name: 'WHATSAPP_SENDER_GUARD_KEY', secretRef: 'guard-key' }
            { name: 'INTELLIMAN_SENDER_MODE', value: consuming ? 'worker' : 'operator' }
          ]
          resources: {
            cpu: 1
            memory: '2Gi'
          }
          volumeMounts: [
            { volumeName: 'sender', mountPath: '/mnt/sender' }
          ]
        }
      ]
    }
  }
}
