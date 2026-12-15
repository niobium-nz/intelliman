// IM-103 F06. Validation only. This image has no subscriber and must not receive queue grants.
var location = 'westus2'
var serviceBus = 'intelliman-sb-test'
var server = 'docker.io/niobiumnz/intelliman@sha256:6ffa9b505cc5c1a75adefc020dc5d1ef4b783ad3110262385403d6102df0a6d0'
var roles = [
  {
    role: 'Dispatcher'
    appId: 'intelliman-dispatcher-test'
    queue: 'dispatchpostcommand'
  }
  {
    role: 'Preprocessor'
    appId: 'intelliman-preprocessor-test'
    queue: 'preprocesspostcommand'
  }
]

resource environment 'Microsoft.App/managedEnvironments@2025-07-01' = {
  name: 'intelliman-aca-test'
  location: location
  properties: {
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
    // Like Azure CLI --logs-destination none, omit the destination value.
    // The resource provider rejects the literal string 'none'.
    appLogsConfiguration: {}
  }
}

resource identities 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = [for role in roles: {
  name: '${role.appId}-identity'
  location: location
}]

resource buses 'Microsoft.App/managedEnvironments/daprComponents@2025-07-01' = [for (role, i) in roles: {
  parent: environment
  name: '${role.appId}-bus'
  properties: {
    componentType: 'pubsub.azure.servicebus.queues'
    version: 'v1'
    ignoreErrors: false
    scopes: [role.appId]
    metadata: [
      {
        name: 'namespaceName'
        value: '${serviceBus}.servicebus.windows.net'
      }
      {
        name: 'azureClientId'
        value: identities[i].properties.clientId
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
        value: '20'
      }
      {
        name: 'handlerTimeoutInSec'
        value: '60'
      }
    ]
  }
}]

resource apps 'Microsoft.App/containerApps@2025-07-01' = [for (role, i) in roles: {
  name: role.appId
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${identities[i].id}': {}
    }
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      dapr: {
        enabled: true
        appId: role.appId
        appPort: 8080
        appProtocol: 'http'
      }
    }
    template: {
      containers: [
        {
          name: 'server'
          image: server
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
          env: [
            {
              name: 'Intelliman__Environment'
              value: 'TEST'
            }
            {
              name: 'Intelliman__Role'
              value: role.role
            }
            {
              name: 'Intelliman__PipelineMode'
              value: 'Direct'
            }
            {
              name: 'Intelliman__Watchers__WhatsApp__Enabled'
              value: 'false'
            }
            {
              name: 'Intelliman__Watchers__FacebookPage__Enabled'
              value: 'false'
            }
          ]
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 1
        rules: [
          {
            name: 'queue'
            custom: {
              type: 'azure-servicebus'
              identity: identities[i].id
              metadata: {
                namespace: serviceBus
                queueName: role.queue
                messageCount: '1'
              }
            }
          }
        ]
      }
    }
  }
  dependsOn: [buses[i]]
}]
