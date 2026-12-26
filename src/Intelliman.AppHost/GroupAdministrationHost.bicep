// #29 private administration role; independent of watchers, AI and queues.
// Common candidate only. Resource names are supplied by the same protected
// environment configuration contract; scope labels existing audit custody,
// never select a runtime capability. Operator mode requires a separately
// reviewed real account/group selection and the exclusive catalog mount.
@allowed(['TEST','PROD'])
param owningScope string
@minLength(2)
@maxLength(32)
param owningAppName string
param managedEnvironmentName string
@minLength(3)
@maxLength(24)
param applicationStateStorageName string
param senderMountName string
param location string
@secure()
param guardKey string
@secure()
param operatorKey string
@secure()
param binding object
@secure()
param administration object
@minLength(64)
@maxLength(64)
param serverDigest string
param routingRevision string
@allowed(['standby','operator'])
param mode string = 'standby'
var aliases = map(items(administration.groups), group => group.key)
var senderName = owningAppName
var enabled = mode == 'operator'
var script = loadTextContent('catalog-worker-bundle.cjs')
var vendor = 'docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf'
var tableContributor = subscriptionResourceId('Microsoft.Authorization/roleDefinitions','0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')
resource environment 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: managedEnvironmentName
}
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: applicationStateStorageName
}
resource tables 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource audit 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: tables
  name: 'GroupAdminAudits'
}
resource mount 'Microsoft.App/managedEnvironments/storages@2025-07-01' existing = {
  parent: environment
  name: senderMountName
}
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: '${senderName}-identity'
  location: location
}
resource auditGrant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(audit.id, identity.id, tableContributor)
  scope: audit
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: tableContributor
  }
}
var groupSecrets = [for (alias,index) in aliases: {
  name: 'group-${index}'
  value: binding.destinationGroups[alias]
}]
var ownerPairs = flatten(map(range(0,length(aliases)),index=>map(range(0,length(administration.groups[aliases[index]].ownerAdminIds)),ownerIndex=> {
  alias: aliases[index]
  index: index
  ownerIndex: ownerIndex
  value: administration.groups[aliases[index]].ownerAdminIds[ownerIndex]
})))
resource admin 'Microsoft.App/containerApps@2025-07-01' = {
  name: senderName
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {'${identity.id}': {}}
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: null
      dapr: null
      secrets: concat([
        {name: 'guard-key',value: guardKey}
        {name: 'operator-key',value: operatorKey}
        {name: 'catalog-slot',value: binding.slot}
        {name: 'catalog-account-fingerprint',value: binding.accountFingerprint}
        {name: 'admin-sender',value: administration.senderId}
        {name: 'operator-tenant',value: administration.operatorTenantId}
        {name: 'operator-subject',value: administration.operatorSubjectId}
        {name: 'admin-groups',value: string(map(aliases,alias=>binding.destinationGroups[alias]))}
      ],groupSecrets,map(ownerPairs, owner=>{name:'owner-${owner.index}-${owner.ownerIndex}',value:owner.value}))
    }
    template: {
      terminationGracePeriodSeconds: 60
      scale: {
        minReplicas: enabled ? 1 : 0
        maxReplicas: 1
        rules: []
      }
      volumes: [{name:'sender',storageType:'AzureFile',storageName:mount.name}]
      containers: [
        {
          name:'admin'
          image:'docker.io/niobiumnz/intelliman@sha256:${serverDigest}'
          resources:{cpu:json('0.5'),memory:'1Gi'}
          env: concat([
            {name:'AZURE_CLIENT_ID',value:identity.properties.clientId}
            {name:'Intelliman__Environment',value:owningScope}
            {name:'Intelliman__Role',value:'Dispatcher'}
            {name:'Intelliman__GroupAdministration__Enabled',value:string(enabled)}
            {name:'Intelliman__GroupAdministration__OwningAppName',value:senderName}
            {name:'Intelliman__RoutingRevision',value:routingRevision}
            {name:'Intelliman__WhatsApp__AccountAlias',value:binding.accountAlias}
            {name:'Intelliman__WhatsApp__CatalogAccountFingerprint',secretRef:'catalog-account-fingerprint'}
            // Both environments use the canonical state endpoint directly;
            // this common candidate requires the reviewed supporting image.
            {name:'Intelliman__Storage__ApplicationState',value:storage.properties.primaryEndpoints.table}
            {name:'Intelliman__GroupAdministration__SenderId',secretRef:'admin-sender'}
            {name:'Intelliman__GroupAdministration__Operator__TenantId',secretRef:'operator-tenant'}
            {name:'Intelliman__GroupAdministration__Operator__SubjectId',secretRef:'operator-subject'}
            {name:'WHATSAPP_SENDER_GUARD_KEY',secretRef:'guard-key'}
            {name:'WHATSAPP_SENDER_OPERATOR_KEY',secretRef:'operator-key'}
          ],map(range(0,length(aliases)),index=>{name:'Intelliman__Destinations__${aliases[index]}__GroupId',secretRef:'group-${index}' }),
            map(ownerPairs,owner=>{name:'Intelliman__GroupAdministration__Groups__${owner.alias}__OwnerAdminIds__${owner.ownerIndex}',secretRef:'owner-${owner.index}-${owner.ownerIndex}'}))
        }
        {
          name:'supervisor'
          image:vendor
          command:['/usr/local/bin/node']
          args:['--eval',script]
          env:[
            {name:'WHATSAPP_SENDER_GUARD_KEY',secretRef:'guard-key'}
            {name:'INTELLIMAN_SENDER_MODE',value:enabled ? 'administration' : 'standby'}
            {name:'INTELLIMAN_CATALOG_SLOT',secretRef:'catalog-slot'}
            {name:'INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT',secretRef:'catalog-account-fingerprint'}
            {name:'INTELLIMAN_ADMIN_GROUPS',secretRef:'admin-groups'}
          ]
          resources:{cpu:1,memory:'2Gi'}
          volumeMounts:[{volumeName:'sender',mountPath:'/mnt/sender'}]
        }
      ]
    }
  }
}
