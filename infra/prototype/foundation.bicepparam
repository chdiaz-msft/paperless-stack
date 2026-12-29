using 'foundation.bicep'

param prefix = 'replacelab'
param vaultName = 'replace-lab-vault'
param pgAdminPassword = az.getSecret('00000000-0000-0000-0000-000000000000', 'replace-hosting-rg', 'replace-lab-vault', 'pg-admin-password')
param alertEmail = 'operator@example.invalid'
param budgetStartDate = '2026-12-01'
