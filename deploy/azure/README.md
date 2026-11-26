# Generic Azure staging

This directory provides infrastructure and migration tooling for the prototype in [Demo-Script.md](../../Demo-Script.md).
It is not the completed document-processing POC.
No live addresses, deployment credentials, or client fixtures are distributed.
Create your own isolated environment and replace every angle-bracket placeholder before running a command.

## Access

| Interface | URL | Private credentials in `.local\access.json` |
| --- | --- | --- |
| Document library | `https://<Azure-FQDN>` | `library_username`, `library_password` |
| Reading assistant | `https://<Azure-FQDN>:8443` | Browser password prompt: `gateway_username`, `gateway_password` |

Account initialization creates `.local\demo-access.txt` containing only demo access details.
Share those details only with authorized reviewers.
Do not share `access.json`: it also contains the administrator password and assistant API token.
The library uses its own login because an additional HTTP password challenge can prevent PDF previews.
Caddy protects the assistant interface and API with HTTPS basic authentication.
Account initialization invalidates imported passwords, sessions, API tokens, and public share links in the target environment.

## Cost and availability

The Bicep defaults select a small general-purpose VM, a Standard SSD, and a static public IP.
Check current regional pricing, subscription quota, and model usage before deploying.
VM deallocation does not stop disk, storage, or public-IP charges.
Cloud-model charges may be outside the staging resource group's budget.
Budget notifications do not cap spending or stop resources.
Retain any applicable subscription spending limit.

Daily shutdown defaults to **01:00 UTC**, with no automatic startup.
The optional resource-group budget notifies subscription Owners at configured thresholds.
Set `monthlyBudgetAmount` to an owner-approved amount.

Run management commands from PowerShell in the repository root:

```powershell
$resourceGroup = '<RESOURCE-GROUP>'
$vmName = '<VM-NAME>'
$hostName = '<Azure-FQDN>'
az vm start --resource-group $resourceGroup --name $vmName
# Deallocate only when no work must continue.
az vm deallocate --resource-group $resourceGroup --name $vmName
ssh -i .\deploy\azure\.local\id_ed25519 `
  -o StrictHostKeyChecking=yes `
  -o UserKnownHostsFile=.\deploy\azure\.local\known_hosts `
  "azureuser@$hostName"
```

Verify the server key through a trusted channel before populating `.local\known_hosts`.
SSH is restricted to the source CIDR supplied in `adminCidr`.
Update that parameter when the administrator's public IP changes.
Inside the Ubuntu VM, use `cd /opt/paperless` and `docker compose ps` for service status.

## Infrastructure and migration

`main.bicep` provisions the VM, network, daily shutdown, private backup storage, managed identity, and optional budget.
`cloud-init.yaml` installs Docker on first boot.
Application images are pinned by digest in `compose.yaml`; only Caddy publishes ports.
PostgreSQL, Redis, Tika, Gotenberg, and application ports remain internal.
Ollama/GPU, Paperless-AI, Open WebUI, and Dozzle are intentionally excluded.

Create a dedicated resource group in your approved region and supply your own SSH public key and administrator source CIDR.
Never use a private key as `adminSshPublicKey` or permit unrestricted SSH.
The following commands provision infrastructure and are not dry runs:

```powershell
$resourceGroup = '<RESOURCE-GROUP>'
$location = '<AZURE-REGION>'
az group create --name $resourceGroup --location $location
az deployment group create --resource-group $resourceGroup `
  --name paperless-staging --template-file .\deploy\azure\main.bicep `
  --parameters publicDnsLabel='<UNIQUE-DNS-LABEL>' `
    adminSshPublicKey='<SSH-PUBLIC-KEY>' adminCidr='<ADMIN-IP>/32'
```

To check the template without provisioning, use `az bicep build --file .\deploy\azure\main.bicep --stdout`.
If enabling the budget, supply `enableBudget=true` and preserve the original `budgetStartDate` on later deployments.
No saved parameter file is required by the generic instructions.

For a fresh migration, first follow the root [Quick Start](../../README.md#quick-start), configure local service `.env` files, and prepare authorized local or synthetic documents.
The migration expects running local containers and the local document/GPT state directories.
A Git clone alone is not a copy of a populated demo.
`prepare.py` reads local service configuration and inspects running containers; `.env.example` files are not runtime credentials.
Keep `.local` private and gitignored.
Restrict its Windows ACL to your user and SYSTEM before generating credentials.

From PowerShell in the repository root:

```powershell
python .\deploy\azure\prepare.py --host '<Azure-FQDN>'
```

This stops and restarts the two local application containers, takes a logical PostgreSQL dump, and packages document files and GPT state into `.local\migration.tar.gz`.
It refuses to overwrite an existing runtime directory.
Do not copy a running PostgreSQL data directory.
The migration tool has no dry-run mode; do not run it merely to validate syntax.

On the new Ubuntu VM, check `sudo cloud-init status --wait --long`.
Upload and extract the archive into an empty `/opt/paperless` with `umask 077`.
From that directory, parse-check `backup.sh` and `restore.sh` with `bash -n` before running either script.
Run `bash restore.sh` only on the intended empty target.
Restore refuses to overwrite an existing database and starts the application services.

After recording the verified server key, initialize target accounts from PowerShell:

```powershell
python .\deploy\azure\prepare.py --host '<Azure-FQDN>' --configure-users
```

Account initialization grants demo/service users document access and rebuilds the permission-aware search index.
It does not modify local application accounts.
Do not repeatedly initialize accounts during a demo.

## Backups and recovery

`backup.sh` stops application writers, takes a PostgreSQL dump and file snapshot, restarts the applications, then uploads to the private backup container using the VM's managed identity.
No storage account keys or public download links are used.
Archives include credentials and document content; restrict access to both local and cloud copies.
Azure encrypts stored backups at rest.
Local retention is seven days; Azure Blob lifecycle retention is fourteen days.

Configure `/opt/paperless/backup.env` with `BACKUP_CONTAINER_URL` from the Bicep output of the same name.
Set restrictive permissions on that file.
Create `/opt/paperless/backups` before enabling cron.
The following optional cron entry runs while the VM is available, before the default shutdown:

```cron
0 0 * * * azureuser /usr/bin/flock -n /opt/paperless/backup.lock /bin/bash /opt/paperless/backup.sh >> /opt/paperless/backups/backup.log 2>&1
```

On the Ubuntu VM, run `bash /opt/paperless/backup.sh` before significant changes.
This is an operational backup, not a dry run.
To recover, download an archive using authorized Azure Blob access, extract into an empty `/opt/paperless`, and run `bash restore.sh` using the pinned Compose images.
Keep restored credentials private and recheck login, previews, PO searches, and assistant access.
The database, media, GPT state, and secrets must come from the same backup.
Deleting the resource group also deletes its backups; export anything needed before teardown.

## Published resources and missing inputs

The generic [implementation plan](../../POC-Implementation-Plan.md) defines scope and acceptance gates.
Private business-context, field-specification, and E2E-demo files are not clone prerequisites.
Client-specific acceptance requires authorized PDFs, reviewed expected values, owner-approved business rules, and permitted model access.
Infrastructure deployment additionally requires a subscription/resource group, region and quota, SSH public key, administrator CIDR, unique DNS label, and approved spending settings.
These inputs are deliberately not fabricated or published.
