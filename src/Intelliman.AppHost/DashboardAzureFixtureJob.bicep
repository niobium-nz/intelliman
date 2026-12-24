// Second-stage #31 disposable TEST runner. Deploy to the same new
// rg-imdashfx-<nonce> only after storage/UAMI model and exact grants read back.
// This creates one stopped/manual Job, not an execution or a new environment.
targetScope = 'resourceGroup'

@minLength(16)
@maxLength(16)
param nonce string
@minLength(40)
@maxLength(40)
param runnerRevision string
@minLength(40)
@maxLength(40)
param runnerTree string

var fixture = 'imdashfx-${nonce}'
var storageName = 'imdashfx${nonce}'
var sdkImage = 'mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17'
var startup = loadTextContent('../../scripts/direct/dashboard-fixture/job-start.sh')
var receipt = loadJsonContent('../../scripts/direct/dashboard-fixture/runner-receipt.json')

resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  scope: resourceGroup('rg-intelliman-test')
  name: 'intelliman-aca-test'
}
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: fixture
}
resource job 'Microsoft.App/jobs@2025-07-01' = {
  name: fixture
  location: 'westus2'
  tags: {
    purpose: 'intelliman-fictional-dashboard-fixture'
    environment: 'TEST'
    nonce: nonce
    source: runnerRevision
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
      triggerType: 'Manual'
      replicaTimeout: 900
      replicaRetryLimit: 0
      manualTriggerConfig: {
        parallelism: 1
        replicaCompletionCount: 1
      }
      identitySettings: [
        {
          identity: identity.id
          lifecycle: 'Main'
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'dashboard-proof'
          image: sdkImage
          command: ['/bin/bash', '-c']
          args: [
            startup
            'imdashfx'
            runnerRevision
            runnerTree
            receipt.packagesSha256
            receipt.locksSha256
            receipt.restoreBuildSha256
            receipt.downloaderSha256
            storageName
            nonce
            identity.properties.clientId
          ]
          resources: {
            cpu: json('1.0')
            memory: '2Gi'
          }
        }
      ]
    }
  }
}

output fixtureJob object = {
  id: job.id
  environment: 'TEST'
  account: storageName
  identityId: identity.id
  manualOnly: true
  maxReplicaSeconds: 900
  maxLiveTestSeconds: 270
  retries: 0
  completionCount: 1
  parallelism: 1
  source: runnerRevision
  tree: runnerTree
  sdk: sdkImage
}
