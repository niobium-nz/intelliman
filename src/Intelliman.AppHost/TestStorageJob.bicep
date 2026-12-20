// IM-111 (#17). Compile only from the private staging directory, never part of a deployment by default.
@allowed(['verify', 'inspect', 'page', 'inspect-page'])
param operation string

@minLength(32)
@maxLength(32)
param trial string

var probe = loadFileAsBase64('probe.gz')
var digest = loadTextContent('probe.sha256')
var release = loadJsonContent('direct-release.json')
var script = '''
set -euo pipefail
umask 077
test "$(id -u)" = 1654
probe="$(mktemp -d)/Intelliman.EdgeStorageCheck.dll"
cd "$(dirname "$probe")"
ln -s /app/*.dll .
test ! -e "$probe" && test ! -L "$probe" || exit 2
printf '%s' "$1" | base64 -d | gzip -dc > "$probe"
printf '%s  %s\n' "$2" "$probe" | sha256sum --check --status
exec dotnet exec --runtimeconfig /app/Intelliman.Server.runtimeconfig.json --depsfile /app/Intelliman.Server.deps.json "$probe" TEST "$3" "$4" "$5"
'''

resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: 'intelliman-aca-test'
}
resource storage 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: 'intelliman-edge-storage-test-identity'
}

resource job 'Microsoft.App/jobs@2025-07-01' = {
  name: 'intelliman-storage-test'
  location: 'westus2'
  tags: {
    purpose: 'intelliman-test-storage-proof'
    operation: operation
    trial: trial
  }
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${storage.id}': {}
    }
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 120
      replicaRetryLimit: 0
      manualTriggerConfig: {
        parallelism: 1
        replicaCompletionCount: 1
      }
    }
    template: {
      containers: [
        {
          name: 'probe'
          image: release.image
          command: ['/bin/bash']
          args: [
            '-c'
            script
            'storage-test'
            probe
            digest
            operation
            trial
            storage.properties.clientId
          ]
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
        }
      ]
    }
  }
}
