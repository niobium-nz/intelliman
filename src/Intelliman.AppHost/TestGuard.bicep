// IM-102 #8. Only an existing synthetic TEST share. No identities, ingress or queues.
param trial string = newGuid()

var probe = loadTextContent('waha-runtime.cjs')
var session = loadTextContent('waha-session.mjs')
var phases = [
  'holder'
  'successor'
]
var location = 'westus2'
var purpose = 'intelliman-im102-synthetic'
var image = 'docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf'

resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: 'intelliman-aca-test'
}

resource mount 'Microsoft.App/managedEnvironments/storages@2025-07-01' existing = {
  parent: environment
  name: 'im102-synthetic'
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
            session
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
            cpu: 1
            memory: '2Gi'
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
