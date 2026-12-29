@minLength(3)
@maxLength(24)
param accountName string
param tier 'Hot' | 'Cool'
param runtimePrincipalId string
param alertEmail string
param budgetStartDate string

module budget 'budget.bicep' = {
  name: 'archive-budget'
  params: {
    alertEmail: alertEmail
    budgetStartDate: budgetStartDate
    amount: 5
  }
}

resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' = {
  name: accountName
  location: tier == 'Hot' ? 'eastus2' : 'centralus'
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    accessTier: tier
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
    allowCrossTenantReplication: false
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    defaultToOAuthAuthentication: true
  }
}

resource blobs 'Microsoft.Storage/storageAccounts/blobServices@2024-01-01' = {
  parent: storage
  name: 'default'
}

resource container 'Microsoft.Storage/storageAccounts/blobServices/containers@2024-01-01' = {
  parent: blobs
  name: 'originals'
  properties: {
    publicAccess: 'None'
  }
}

// Lock is a separate, irreversible custodian action, never a normal deployment.
resource retention 'Microsoft.Storage/storageAccounts/blobServices/containers/immutabilityPolicies@2024-01-01' = {
  parent: container
  name: 'default'
  properties: {
    immutabilityPeriodSinceCreationInDays: 2557
    allowProtectedAppendWrites: false
    allowProtectedAppendWritesAll: false
  }
}

resource dataRole 'Microsoft.Authorization/roleDefinitions@2022-04-01' = {
  name: guid(resourceGroup().id, 'lab-archive-data')
  properties: {
    roleName: 'Lab archive data ${uniqueString(resourceGroup().id)}'
    type: 'CustomRole'
    assignableScopes: [resourceGroup().id]
    permissions: [
      {
        actions: []
        dataActions: [
          'Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read'
          'Microsoft.Storage/storageAccounts/blobServices/containers/blobs/write'
        ]
      }
    ]
  }
}

resource grant 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: container
  name: guid(container.id, runtimePrincipalId, dataRole.id)
  properties: {
    roleDefinitionId: dataRole.id
    principalId: runtimePrincipalId
    principalType: 'ServicePrincipal'
  }
  dependsOn: [retention]
}

resource protect 'Microsoft.Authorization/locks@2020-05-01' = {
  name: 'preserve-archive'
  properties: {
    level: 'CanNotDelete'
    notes: 'Independent archive custodian approval required. Not a substitute for locked WORM.'
  }
  dependsOn: [grant]
}

output containerId string = container.id
output containerUrl string = '${storage.properties.primaryEndpoints.blob}${container.name}'
