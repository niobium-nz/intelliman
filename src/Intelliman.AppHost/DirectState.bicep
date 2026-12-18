// IM-111. Export the two Direct tables without changing the account, access, queues or applications.
resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: '__ACCOUNT__'
}

resource service 'Microsoft.Storage/storageAccounts/tableServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}

resource observations 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: service
  name: '__OBSERVATIONS__'
  properties: {}
}

resource progress 'Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01' = {
  parent: service
  name: '__PROGRESS__'
  properties: {}
}
