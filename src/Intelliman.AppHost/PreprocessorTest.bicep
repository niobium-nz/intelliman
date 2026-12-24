// IM-120 candidate, TEST only. No default worker activation or provider key.
// The existing separate TEST Preprocessor identity/app name is reused.
@description('Exact verified Server image digest, including the optional AI adapter.')
param serverImage string
@description('Enable the TEST worker only after independent profile, queue and provider acceptance.')
param enableWorker bool = false
@secure()
param providerKey string = ''
@secure()
@description('Private exact route projection, profile and provider environment settings. Do not include the credential or another role.')
param privateSettings object = {}

var location = 'westus2'
var appId = 'intelliman-preprocessor-test'
var component = '${appId}-bus'
resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: 'intelliman-aca-test'
}
resource edge 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-storage-test-identity'
}
resource edgePublisher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-publisher-test-identity'
}
resource dispatcher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-dispatcher-test-identity'
}
resource preprocessor 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: '${appId}-identity'
}
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: 'intellimanstdtest'
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource inputTable 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: 'PreprocessInputs'
  properties: {}
}
resource resultTable 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: 'RewriteResults'
  properties: {}
}
resource publications 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' existing = {
  parent: tables
  name: 'PublicationIntents'
}
resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource media 'Microsoft.Storage/storageAccounts/blobServices/containers@2024-01-01' existing = {
  parent: blobService
  name: 'intelliman-media'
}
resource bus 'Microsoft.ServiceBus/namespaces@2024-01-01' existing = {
  name: 'intelliman-sb-test'
}
resource inputQueue 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' existing = {
  parent: bus
  name: 'preprocesspostcommand'
}
resource dispatch 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' existing = {
  parent: bus
  name: 'dispatchpostcommand'
}
var tableReader = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','76199698-9eea-4c19-bc75-cec21354c6b6')
var tableWriter = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
var blobWriter = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','ba92f5b4-2d11-453d-a403-e96b0029c9fe')
var send = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','69a216fc-b8fb-44d8-bc22-1f3c2cd27a39')
var receive = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0')
resource edgeInput 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: inputTable
  name: guid(inputTable.id,edge.id,tableWriter)
  properties: {
    roleDefinitionId: tableWriter
    principalType: 'ServicePrincipal'
    principalId: edge.properties.principalId
  }
}
resource edgeQueue 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: inputQueue
  name: guid(inputQueue.id,edgePublisher.id,send)
  properties: {
    roleDefinitionId: send
    principalType: 'ServicePrincipal'
    principalId: edgePublisher.properties.principalId
  }
}
resource preInput 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: inputTable
  name: guid(inputTable.id,preprocessor.id,tableWriter)
  properties: {
    roleDefinitionId: tableWriter
    principalType: 'ServicePrincipal'
    principalId: preprocessor.properties.principalId
  }
}
resource preResult 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: resultTable
  name: guid(resultTable.id,preprocessor.id,tableWriter)
  properties: {
    roleDefinitionId: tableWriter
    principalType: 'ServicePrincipal'
    principalId: preprocessor.properties.principalId
  }
}
resource prePublication 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: publications
  name: guid(publications.id,preprocessor.id,tableWriter)
  properties: {
    roleDefinitionId: tableWriter
    principalType: 'ServicePrincipal'
    principalId: preprocessor.properties.principalId
  }
}
resource preMedia 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: media
  name: guid(media.id,preprocessor.id,blobWriter)
  properties: {
    roleDefinitionId: blobWriter
    principalType: 'ServicePrincipal'
    principalId: preprocessor.properties.principalId
  }
}
resource preQueue 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: inputQueue
  name: guid(inputQueue.id,preprocessor.id,receive)
  properties: {
    roleDefinitionId: receive
    principalType: 'ServicePrincipal'
    principalId: preprocessor.properties.principalId
  }
}
resource preSend 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: dispatch
  name: guid(dispatch.id,preprocessor.id,send)
  properties: {
    roleDefinitionId: send
    principalType: 'ServicePrincipal'
    principalId: preprocessor.properties.principalId
  }
}
resource senderInput 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: inputTable
  name: guid(inputTable.id,dispatcher.id,tableReader)
  properties: {
    roleDefinitionId: tableReader
    principalType: 'ServicePrincipal'
    principalId: dispatcher.properties.principalId
  }
}
resource senderResult 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: resultTable
  name: guid(resultTable.id,dispatcher.id,tableReader)
  properties: {
    roleDefinitionId: tableReader
    principalType: 'ServicePrincipal'
    principalId: dispatcher.properties.principalId
  }
}
resource dapr 'Microsoft.App/managedEnvironments/daprComponents@2025-07-01' = {
  parent: environment
  name: component
  properties: {
    componentType: 'pubsub.azure.servicebus.queues'
    version: 'v1'
    ignoreErrors: false
    scopes: [appId]
    metadata: [
      {
        name: 'namespaceName'
        value: '${bus.name}.servicebus.windows.net'
      }
      {
        name: 'azureClientId'
        value: preprocessor.properties.clientId
      }
      {
        name: 'disableEntityManagement'
        value: 'true'
      }
      {
        name: 'maxActiveMessages'
        value: '1'
      }
      {
        name: 'maxConcurrentHandlers'
        value: '1'
      }
      {
        name: 'lockRenewalInSec'
        value: '30'
      }
      {
        name: 'handlerTimeoutInSec'
        value: '115'
      }
    ]
  }
}
resource app 'Microsoft.App/containerApps@2025-07-01' = {
  name: appId
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${preprocessor.id}': {}
    }
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      dapr: {
        enabled: enableWorker
        appId: appId
        appPort: 8080
        appProtocol: 'http'
      }
      secrets: enableWorker ? [
        {
          name: 'preprocess-provider-key'
          value: providerKey
        }
      ] : []
    }
    template: {
      containers: [
        {
          name: 'server'
          image: serverImage
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: concat([
            {
              name: 'Intelliman__Environment'
              value: 'TEST'
            }
            {
              name: 'Intelliman__Role'
              value: 'Preprocessor'
            }
            {
              name: 'Intelliman__Preprocessing__Enabled'
              value: enableWorker ? 'true' : 'false'
            }
            {
              name: 'Intelliman__Dapr__AppId'
              value: appId
            }
            {
              name: 'Intelliman__Dapr__PubSubName'
              value: component
            }
            {
              name: 'AZURE_CLIENT_ID'
              value: preprocessor.properties.clientId
            }
            {
              name: 'Intelliman__Storage__Media'
              value: storage.properties.primaryEndpoints.blob
            }
            {
              name: 'Intelliman__Storage__ApplicationState'
              value: storage.properties.primaryEndpoints.table
            }
          ], enableWorker ? concat(privateSettings.?environment ?? [], [
            {
              name: 'OPENAI_API_KEY'
              secretRef: 'preprocess-provider-key'
            }
          ]) : [])
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 1
        rules: enableWorker ? [
          {
            name: 'preprocess-queue'
            custom: {
              type: 'azure-servicebus'
              identity: preprocessor.id
              metadata: {
                namespace: bus.name
                queueName: inputQueue.name
                messageCount: '1'
              }
            }
          }
          {
            name: 'preprocess-recovery'
            custom: {
              type: 'cron'
              metadata: {
                timezone: 'Etc/UTC'
                start: '0 * * * *'
                end: '15 * * * *'
                desiredReplicas: '1'
              }
            }
          }
        ] : []
      }
    }
  }
  dependsOn: [
    dapr
    preInput
    preResult
    prePublication
    preMedia
    preQueue
    preSend
  ]
}
