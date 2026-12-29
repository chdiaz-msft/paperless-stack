@description('Use a dedicated inference resource group outside all hosting budgets.')
param accountName string
param runtimePrincipalId string
@minValue(1)
param capacity int
@minLength(1)
param modelVersion string

resource account 'Microsoft.CognitiveServices/accounts@2025-06-01' = {
  name: accountName
  location: 'eastus2'
  kind: 'OpenAI'
  sku: { name: 'S0' }
  properties: {
    customSubDomainName: accountName
    disableLocalAuth: true
  }
}

resource mini 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = {
  parent: account
  name: 'gpt-5-4-mini'
  sku: {
    name: 'DataZoneStandard'
    capacity: capacity
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: 'gpt-5.4-mini'
      version: modelVersion
    }
    versionUpgradeOption: 'NoAutoUpgrade'
  }
}

var openAiUser = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd')
resource infer 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: account
  name: guid(account.id, runtimePrincipalId, openAiUser)
  properties: {
    roleDefinitionId: openAiUser
    principalId: runtimePrincipalId
    principalType: 'ServicePrincipal'
  }
}

// The account's generic endpoint can be regional. The OpenAI SDK needs the custom host.
output endpoint string = 'https://${account.name}.openai.azure.com/'
output deploymentName string = mini.name
