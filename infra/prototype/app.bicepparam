using 'app.bicep'

param prefix = 'replacelab'
param vaultName = 'replace-lab-vault'
param imageDigest = 'sha256:0000000000000000000000000000000000000000000000000000000000000000'
param primaryUrl = 'https://replaceprimary.blob.core.windows.net/originals'
param secondaryUrl = 'https://replacesecondary.blob.core.windows.net/originals'
param openAiEndpoint = 'https://replace-lab-model.openai.azure.com/'
param openAiDeployment = 'gpt-5-4-mini'
param intakeEnabled = false
