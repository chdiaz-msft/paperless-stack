@minLength(3)
@maxLength(20)
param prefix string
param vaultName string
@minLength(71)
@maxLength(71)
param imageDigest string
param primaryUrl string
param secondaryUrl string
param openAiEndpoint string
param openAiDeployment string
param intakeEnabled bool = false

resource runtime 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: '${prefix}-runtime'
}

resource registry 'Microsoft.ContainerRegistry/registries@2025-11-01' existing = {
  name: '${prefix}acr'
}

resource vault 'Microsoft.KeyVault/vaults@2023-07-01' existing = {
  name: vaultName
}

resource postgres 'Microsoft.DBforPostgreSQL/flexibleServers@2025-08-01' existing = {
  name: '${prefix}-pg'
}

resource plan 'Microsoft.Web/serverfarms@2024-11-01' existing = {
  name: '${prefix}-plan'
}

resource subnet 'Microsoft.Network/virtualNetworks/subnets@2024-05-01' existing = {
  name: '${prefix}-vnet/app'
}

var siteName = '${prefix}-web'
var digest = startsWith(imageDigest, 'sha256:') ? imageDigest : fail('Expected sha256 image digest')
var settings = {
  WEBSITES_PORT: '8000'
  WEBSITES_ENABLE_APP_SERVICE_STORAGE: 'false'
  AZURE_CLIENT_ID: runtime.properties.clientId
  AZURE_OPENAI_ENDPOINT: openAiEndpoint
  AZURE_OPENAI_DEPLOYMENT: openAiDeployment
  DJANGO_SETTINGS_MODULE: 'poc.settings.prod'
  DJANGO_SECRET_KEY: '@Microsoft.KeyVault(SecretUri=${vault.properties.vaultUri}secrets/django-secret-key)'
  DJANGO_ALLOWED_HOSTS: string(['${siteName}.azurewebsites.net'])
  DJANGO_DB_HOST: postgres.properties.fullyQualifiedDomainName
  DJANGO_DB_NAME: 'documents'
  DJANGO_DB_USER: 'documents'
  DJANGO_DB_PASSWORD: '@Microsoft.KeyVault(SecretUri=${vault.properties.vaultUri}secrets/db-password)'
  PGSSLMODE: 'verify-full'
  PGSSLROOTCERT: '/etc/ssl/certs/ca-certificates.crt'
  LAB_STANDALONE: 'true'
  LAB_RELEASE: digest
  LAB_PRIMARY_URL: primaryUrl
  LAB_SECONDARY_URL: primaryUrl != secondaryUrl ? secondaryUrl : fail('Distinct archives required')
  LAB_INTAKE_ENABLED: string(intakeEnabled)
}

resource site 'Microsoft.Web/sites@2024-11-01' = {
  name: siteName
  location: 'eastus2'
  kind: 'app,linux,container'
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${runtime.id}': {} }
  }
  properties: {
    serverFarmId: plan.id
    virtualNetworkSubnetId: subnet.id
    keyVaultReferenceIdentity: runtime.id
    httpsOnly: true
    clientAffinityEnabled: false
    siteConfig: {
      alwaysOn: true
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      scmMinTlsVersion: '1.2'
      acrUseManagedIdentityCreds: true
      acrUserManagedIdentityID: runtime.properties.clientId
      linuxFxVersion: 'DOCKER|${registry.properties.loginServer}/document-lab@${digest}'
      appSettings: map(items(settings), setting => {
        name: setting.key
        value: setting.value
      })
    }
  }
}

resource ftp 'Microsoft.Web/sites/basicPublishingCredentialsPolicies@2024-11-01' = {
  parent: site
  name: 'ftp'
  properties: { allow: false }
}

resource scm 'Microsoft.Web/sites/basicPublishingCredentialsPolicies@2024-11-01' = {
  parent: site
  name: 'scm'
  properties: { allow: false }
  dependsOn: [ftp]
}

output appName string = site.name
output hostname string = site.properties.defaultHostName
