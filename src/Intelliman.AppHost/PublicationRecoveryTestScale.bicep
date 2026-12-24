// Output-only scale projection, no application resources modified.
// A reviewed host template must consume this exact projection before any activation.
@allowed([
  'standby'
  'stopped'
  'consume'
])
param mode string = 'standby'
param recoveryEnabled bool = false

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-dispatcher-test-identity'
}

var queueRule = {
  name: 'queue'
  custom: {
    type: 'azure-servicebus'
    identity: identity.id
    metadata: {
      namespace: 'intelliman-sb-test'
      queueName: 'dispatchpostcommand'
      messageCount: '1'
    }
  }
}
// Fifteen minute awake window each UTC hour; periodic loop also runs during ordinary queue activity.
var cronRule = {
  name: 'publication-recovery'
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
output scale object = {
  minReplicas: 0
  maxReplicas: 1
  rules: mode == 'consume' ? concat([queueRule], recoveryEnabled ? [cronRule] : []) : []
}
output runRecovery bool = mode == 'consume' && recoveryEnabled
