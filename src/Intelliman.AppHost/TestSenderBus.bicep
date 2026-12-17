// IM-103 #9. Only the paired TEST consumer can load this component.
// The F06 application must be stopped before the paired worker can subscribe.
resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: 'intelliman-aca-test'
}
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-dispatcher-test-identity'
}
resource component 'Microsoft.App/managedEnvironments/daprComponents@2025-07-01' = {
  parent: environment
  name: 'intelliman-sender-test-bus'
  properties: {
    componentType: 'pubsub.azure.servicebus.queues'
    version: 'v1'
    ignoreErrors: false
    scopes: ['intelliman-sender-test']
    metadata: [
      {
        name: 'namespaceName'
        value: 'intelliman-sb-test.servicebus.windows.net'
      }
      {
        name: 'azureClientId'
        value: identity.properties.clientId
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
}
