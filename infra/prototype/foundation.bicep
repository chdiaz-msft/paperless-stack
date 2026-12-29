@description('Globally unique lowercase alphanumeric stem, shared with app.bicep.')
@minLength(3)
@maxLength(20)
param prefix string
param vaultName string
@secure()
param pgAdminPassword string
param alertEmail string
param budgetStartDate string

var location = 'eastus2'

module budget 'budget.bicep' = {
  name: 'hosting-budget'
  params: {
    alertEmail: alertEmail
    budgetStartDate: budgetStartDate
    amount: 90
  }
}

resource runtime 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: '${prefix}-runtime'
  location: location
}

resource registry 'Microsoft.ContainerRegistry/registries@2025-11-01' = {
  name: '${prefix}acr'
  location: location
  sku: { name: 'Basic' }
  properties: {
    adminUserEnabled: false
    anonymousPullEnabled: false
    roleAssignmentMode: 'LegacyRegistryPermissions'
  }
}

var acrPull = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')
resource pull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: registry
  name: guid(registry.id, runtime.id, acrPull)
  properties: {
    roleDefinitionId: acrPull
    principalId: runtime.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource vault 'Microsoft.KeyVault/vaults@2023-07-01' existing = {
  name: vaultName
}

var secretNames = ['django-secret-key', 'db-password']
resource secrets 'Microsoft.KeyVault/vaults/secrets@2023-07-01' existing = [for secretName in secretNames: {
  parent: vault
  name: secretName
}]

var readSecret = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6')
resource read 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (secretName, i) in secretNames: {
  scope: secrets[i]
  name: guid(vault.id, secretName, runtime.id, readSecret)
  properties: {
    roleDefinitionId: readSecret
    principalId: runtime.properties.principalId
    principalType: 'ServicePrincipal'
  }
}]

resource plan 'Microsoft.Web/serverfarms@2024-11-01' = {
  name: '${prefix}-plan'
  location: location
  kind: 'linux'
  sku: {
    name: 'B2'
    tier: 'Basic'
    capacity: 1
  }
  properties: { reserved: true }
}

module postgres 'database.bicep' = {
  name: 'lab-database'
  params: {
    prefix: prefix
    location: location
    pgAdminPassword: pgAdminPassword
  }
}

module monitoring 'monitoring.bicep' = {
  name: 'lab-monitoring'
  params: {
    alertEmail: alertEmail
    serverId: postgres.outputs.serverId
  }
}

output registryName string = registry.name
output registryLoginServer string = registry.properties.loginServer
output runtimePrincipalId string = runtime.properties.principalId
output runtimeClientId string = runtime.properties.clientId
output appName string = '${prefix}-web'
output databaseHost string = postgres.outputs.databaseHost
