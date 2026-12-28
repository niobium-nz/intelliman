// Shared stopped-capable Preprocessor role. All physical scope names come
// from the owning environment configuration. No default provisioning or
// worker activation; existing data roles remain at their exact resources.
// Incremental deployment only. False resource conditions are not a stop,
// deletion or rollback mechanism. Never deploy this model in Complete mode.
@allowed([
  'TEST'
  'PROD'
])
param deploymentStage string
param deploymentLocation string
param preprocessorAppName string
param hostingEnvironmentName string
@minLength(3)
@maxLength(128)
param edgeStorageIdentityName string
@minLength(3)
@maxLength(128)
param edgePublisherIdentityName string
@minLength(3)
@maxLength(128)
param dispatcherIdentityName string
@minLength(3)
@maxLength(128)
param preprocessorIdentityName string
@minLength(3)
@maxLength(24)
param storageAccountName string
@minLength(6)
@maxLength(50)
param serviceBusNamespaceName string
param edgePublisherAppName string
param edgePublisherComponentName string
@description('Only a reviewed exact same-environment infrastructure plan may provision the existing role scopes.')
param provision bool = false
@description('Exact verified Server image digest, including the optional AI adapter.')
param serverImage string
@description('Enable the owning worker only after independent profile, queue and provider acceptance.')
param enableWorker bool = false
@secure()
param providerKey string = ''
@secure()
@description('Exact shared canonical Edge route snapshot; no provider secrets or physical group addresses.')
param routeProjection object = {}
param configurationVersion string = ''
@secure()
@description('Private typed provider settings and profiles, only this role.')
param profileProjection object = {}


var location = deploymentLocation
var stage = deploymentStage
var appId = preprocessorAppName
var component = '${appId}-bus'
var identities = [
  toLower(edgeStorageIdentityName)
  toLower(edgePublisherIdentityName)
  toLower(dispatcherIdentityName)
  toLower(preprocessorIdentityName)
]
var admitted = provision && length(union(identities, identities)) == length(identities) && !contains(identities, '') && !empty(location) && !empty(appId) && !empty(hostingEnvironmentName) && !empty(storageAccountName) && !empty(serviceBusNamespaceName) && !empty(edgePublisherAppName) && !empty(edgePublisherComponentName) && toLower(appId) != toLower(edgePublisherAppName) && toLower(component) != toLower(edgePublisherComponentName)
var consuming = admitted && enableWorker && !empty(configurationVersion) && trim(configurationVersion) == configurationVersion && length(configurationVersion) <= 128 && (routeProjection.?environment ?? '') == stage && (routeProjection.?role ?? '') == 'Edge' && (routeProjection.?routingRevision ?? '') == configurationVersion && (routeProjection.?preprocessingEnabled ?? false) && length(filter(routeProjection.?routes ?? [], route => route.queue)) > 0 && (profileProjection.?provider ?? '') == 'OpenAI' && !empty(profileProjection.?endpoint ?? '') && !empty(profileProjection.?model ?? '') && !empty(profileProjection.?profiles ?? []) && !empty(providerKey)
var routeEnv = flatten(map(routeProjection.?routes ?? [], route => concat([
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__SourceId'
    value: route.sourceId
  }
], route.queue ? [
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__NextHop__Kind'
    value: 'Queue'
  }
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__NextHop__Queue'
    value: 'preprocesspostcommand'
  }
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__Preprocess__ProfileId'
    value: route.profileId
  }
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__Preprocess__ProfileVersion'
    value: route.profileVersion
  }
] : route.explicit ? [
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__NextHop__Kind'
    value: 'Destination'
  }
] : [], flatten(map(range(0, length(route.targets)), index => route.scoped ? [
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__${route.queue ? 'Preprocess__' : 'NextHop__'}Destinations__${index}__AccountAlias'
    value: route.targets[index].accountAlias
  }
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__${route.queue ? 'Preprocess__' : 'NextHop__'}Destinations__${index}__GroupAlias'
    value: route.targets[index].groupAlias
  }
] : [
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__${route.queue ? 'Preprocess__' : route.explicit ? 'NextHop__' : ''}Destinations__${index}'
    value: route.targets[index].groupAlias
  }
])))))

var profileEnv = flatten(map(profileProjection.?profiles ?? [], profile => concat([
  { name: 'Intelliman__Preprocessing__Profiles__${profile.id}__Version', value: profile.version }
  { name: 'Intelliman__Preprocessing__Profiles__${profile.id}__Instructions', value: profile.instructions }
  { name: 'Intelliman__Preprocessing__Profiles__${profile.id}__MaximumTextLength', value: string(profile.maximumTextLength) }
], map(range(0, length(profile.requiredVerbatim)), index => {
  name: 'Intelliman__Preprocessing__Profiles__${profile.id}__RequiredVerbatim__${index}'
  value: profile.requiredVerbatim[index]
}))))
resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: hostingEnvironmentName
}
resource edge 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: edgeStorageIdentityName
}
resource edgePublisher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: edgePublisherIdentityName
}
resource dispatcher 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: dispatcherIdentityName
}
resource preprocessor 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: preprocessorIdentityName
}
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: storageAccountName
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource inputTable 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = if (admitted) {
  parent: tables
  name: 'PreprocessInputs'
  properties: {}
}
resource resultTable 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = if (admitted) {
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
  name: serviceBusNamespaceName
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
resource edgeInput 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (admitted) {
  scope: inputTable
  name: guid(inputTable!.id,edge.id,tableWriter)
  properties: {
    roleDefinitionId: tableWriter
    principalType: 'ServicePrincipal'
    principalId: edge.properties.principalId
  }
}
resource edgeQueue 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (admitted) {
  scope: inputQueue
  name: guid(inputQueue.id,edgePublisher.id,send)
  properties: {
    roleDefinitionId: send
    principalType: 'ServicePrincipal'
    principalId: edgePublisher.properties.principalId
  }
}
resource preInput 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (admitted) {
  scope: inputTable
  name: guid(inputTable!.id,preprocessor.id,tableWriter)
  properties: {
    roleDefinitionId: tableWriter
    principalType: 'ServicePrincipal'
    principalId: preprocessor.properties.principalId
  }
}
resource preResult 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (admitted) {
  scope: resultTable
  name: guid(resultTable!.id,preprocessor.id,tableWriter)
  properties: {
    roleDefinitionId: tableWriter
    principalType: 'ServicePrincipal'
    principalId: preprocessor.properties.principalId
  }
}
resource prePublication 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (admitted) {
  scope: publications
  name: guid(publications.id,preprocessor.id,tableWriter)
  properties: {
    roleDefinitionId: tableWriter
    principalType: 'ServicePrincipal'
    principalId: preprocessor.properties.principalId
  }
}
resource preMedia 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (admitted) {
  scope: media
  name: guid(media.id,preprocessor.id,blobWriter)
  properties: {
    roleDefinitionId: blobWriter
    principalType: 'ServicePrincipal'
    principalId: preprocessor.properties.principalId
  }
}
resource preQueue 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (admitted) {
  scope: inputQueue
  name: guid(inputQueue.id,preprocessor.id,receive)
  properties: {
    roleDefinitionId: receive
    principalType: 'ServicePrincipal'
    principalId: preprocessor.properties.principalId
  }
}
resource preSend 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (admitted) {
  scope: dispatch
  name: guid(dispatch.id,preprocessor.id,send)
  properties: {
    roleDefinitionId: send
    principalType: 'ServicePrincipal'
    principalId: preprocessor.properties.principalId
  }
}
resource senderInput 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (admitted) {
  scope: inputTable
  name: guid(inputTable!.id,dispatcher.id,tableReader)
  properties: {
    roleDefinitionId: tableReader
    principalType: 'ServicePrincipal'
    principalId: dispatcher.properties.principalId
  }
}
resource senderResult 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (admitted) {
  scope: resultTable
  name: guid(resultTable!.id,dispatcher.id,tableReader)
  properties: {
    roleDefinitionId: tableReader
    principalType: 'ServicePrincipal'
    principalId: dispatcher.properties.principalId
  }
}
resource dapr 'Microsoft.App/managedEnvironments/daprComponents@2025-07-01' = if (admitted) {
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
        name: 'allowedTopics'
        value: 'preprocesspostcommand,dispatchpostcommand'
      }
      {
        name: 'publishingScopes'
        value: '${appId}=dispatchpostcommand'
      }
      {
        name: 'subscriptionScopes'
        value: '${appId}=preprocesspostcommand'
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
resource app 'Microsoft.App/containerApps@2025-07-01' = if (admitted) {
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
      ingress: null
      dapr: {
        enabled: consuming
        appId: appId
        appPort: 8080
        appProtocol: 'http'
      }
      secrets: consuming ? [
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
              value: stage
            }
            {
              name: 'Intelliman__Role'
              value: 'Preprocessor'
            }
            {
              name: 'Intelliman__Preprocessing__Enabled'
              value: string(consuming)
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
          ], consuming ? concat(routeEnv, profileEnv, [
            { name: 'Intelliman__RoutingRevision', value: configurationVersion }
            { name: 'Intelliman__Dapr__PublisherAppId', value: edgePublisherAppName }
            { name: 'Intelliman__Dapr__PublisherComponent', value: edgePublisherComponentName }
            { name: 'Intelliman__Preprocessing__Provider', value: profileProjection.provider }
            { name: 'Intelliman__Preprocessing__Endpoint', value: profileProjection.endpoint }
            { name: 'Intelliman__Preprocessing__Model', value: profileProjection.model }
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
        rules: consuming ? [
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
