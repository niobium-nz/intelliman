// #171 isolated TEST operator only. No public registry publication, ingress, queue or worker.
// Uses the official SDK to compile one approved public source commit on the TEST host.
@minLength(40)
@maxLength(40)
param sourceRevision string

@secure()
@minLength(32)
@maxLength(128)
param operatorKey string

@secure()
@minLength(32)
@maxLength(128)
param runtimeKey string

param openOperator bool = false

// Historical logical names from the authenticated original owner only.
param legacyLinks object = {}

var location = 'westus2'
var startup = loadTextContent('onboarding-test-start.sh')
var vendorStartup = loadTextContent('onboarding-waha-start.sh')
var sdk = 'mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17'
var vendor = 'docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf'

resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: 'intelliman-aca-test'
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-dispatcher-test-identity'
}

resource state 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstdtest'
}

// The media account never provides an SMB key. Use one NEW share in the existing TEST file account.
resource files 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanpocfilestest'
}

resource service 'Microsoft.Storage/storageAccounts/fileServices@2024-01-01' existing = {
  parent: files
  name: 'default'
}

resource auth 'Microsoft.Storage/storageAccounts/fileServices/shares@2024-01-01' = {
  parent: service
  name: 'onboarding-sender-test'
  properties: {
    enabledProtocols: 'SMB'
    shareQuota: 1
    accessTier: 'TransactionOptimized'
  }
}

resource mount 'Microsoft.App/managedEnvironments/storages@2025-07-01' = {
  parent: environment
  name: 'onboarding-sender-test'
  properties: {
    azureFile: {
      accessMode: 'ReadWrite'
      accountName: files.name
      accountKey: files.listKeys().keys[0].value
      shareName: auth.name
    }
  }
}

resource onboardingApp 'Microsoft.App/containerApps@2025-07-01' = {
  name: 'intelliman-onboarding-test'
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
      dapr: null
      secrets: [
        { name: 'onboarding-operator', value: operatorKey }
        { name: 'onboarding-runtime', value: runtimeKey }
      ]
    }
    template: {
      scale: {
        minReplicas: openOperator ? 1 : 0
        maxReplicas: 1
        rules: []
      }
      volumes: [
        { name: 'onboarding-auth', storageType: 'AzureFile', storageName: mount.name }
      ]
      containers: [
        {
          name: 'operator'
          image: sdk
          command: ['/bin/bash', '-c']
          args: [startup]
          env: [
            { name: 'INTELLIMAN_SOURCE_REVISION', value: sourceRevision }
            { name: 'ASPNETCORE_ENVIRONMENT', value: 'Production' }
            { name: 'ASPNETCORE_URLS', value: 'http://127.0.0.1:8080' }
            { name: 'DOTNET_CLI_TELEMETRY_OPTOUT', value: '1' }
            { name: 'Intelliman__Environment', value: 'TEST' }
            { name: 'Intelliman__Role', value: 'Dispatcher' }
            { name: 'Intelliman__WhatsAppOnboarding__Enabled', value: 'true' }
            { name: 'Intelliman__WhatsAppOnboarding__Test__TableEndpoint', value: state.properties.primaryEndpoints.table }
            { name: 'Intelliman__WhatsAppOnboarding__Test__ClientId', value: identity.properties.clientId }
            { name: 'Intelliman__WhatsAppOnboarding__Test__LegacyLinksJson', value: string(legacyLinks) }
            { name: 'Intelliman__WhatsAppOnboarding__Test__OperatorKey', secretRef: 'onboarding-operator' }
            { name: 'Intelliman__WhatsAppOnboarding__Test__RuntimeKey', secretRef: 'onboarding-runtime' }
          ]
          resources: { cpu: json('1.0'), memory: '2Gi' }
        }
        {
          name: 'onboarding-waha'
          image: vendor
          command: ['/bin/sh', '-c']
          args: [vendorStartup, 'onboarding-waha', 'cifs']
          probes: [
            {
              type: 'Startup'
              tcpSocket: { port: 3108 }
              periodSeconds: 2
              timeoutSeconds: 1
              failureThreshold: 30
            }
            {
              type: 'Readiness'
              tcpSocket: { port: 3108 }
              periodSeconds: 3
              timeoutSeconds: 1
              failureThreshold: 3
            }
          ]
          env: [
            { name: 'WHATSAPP_API_PORT', value: '3108' }
            { name: 'WHATSAPP_DEFAULT_ENGINE', value: 'NOWEB' }
            { name: 'WHATSAPP_SWAGGER_ENABLED', value: 'False' }
            { name: 'WAHA_DASHBOARD_ENABLED', value: 'False' }
            { name: 'WAHA_PRINT_QR', value: 'False' }
            { name: 'WAHA_API_KEY', secretRef: 'onboarding-runtime' }
          ]
          volumeMounts: [
            { volumeName: 'onboarding-auth', mountPath: '/mnt/onboarding' }
          ]
          resources: { cpu: json('0.5'), memory: '1Gi' }
        }
      ]
    }
  }
}

output appName string = onboardingApp.name
