// IM-102 #8. Only an existing synthetic TEST share. No identities, ingress or queues.
param trial string = newGuid()

var probe = loadTextContent('waha-runtime.cjs')
var session = loadTextContent('waha-session.mjs')
var dispatcher = loadTextContent('dispatcher-crash.sh')
// Protected main 68e408a, anonymous digest pull checked in run 49775768165.
var server = 'docker.io/niobiumnz/intelliman@sha256:99ad9d0309a35392849e5c8db7413f5b9dc41db6b676db383a0ae8d65ff102b5'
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
        {
          name: 'control'
          storageType: 'EmptyDir'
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
            {
              volumeName: 'control'
              mountPath: '/mnt/test-control'
            }
          ]
        }
        {
          name: 'dispatcher'
          image: server
          command: ['/bin/bash']
          args: [
            '-c'
            dispatcher
          ]
          env: [
            {
              name: 'INTELLIMAN_FILES_PHASE'
              value: phase
            }
          ]
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
          volumeMounts: [
            {
              volumeName: 'control'
              mountPath: '/mnt/test-control'
            }
          ]
        }
      ]
    }
  }
}]
