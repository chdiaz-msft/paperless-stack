# Prototype resource boundaries

All entry points target **one existing resource group** each. The `.bicepparam` files are examples, not deployable approvals. Replace all placeholders, including the UTC first day of the initial billing month (keep that date on subsequent updates). Compile locally with `bicep build <file>.bicep --no-restore --stdout` and `bicep build-params <file>.bicepparam --no-restore --stdout`. No account is needed. Compilation does **not** verify availability, billing, policy state or permissions.

Before any cloud operation obtain owner authorization for the exact subscription, spend, region, data processing and identities. Review incremental what-if separately per group. Stop on unexpected changes, unsupported features, shared administrative control of the two archives, or projected hosting over $100/month. Use dedicated scopes; do not reuse staging.

1. **Hosting / `foundation.bicep`.** Confirm East US 2 Linux B2, ACR Basic with registry RBAC, PostgreSQL Flexible Server 18 B1ms with 32 GB and `PG_TRGM`, and an unused `10.84.0.0/16`. Check quota, current prices and restore support. Supply an existing RBAC Key Vault in this group with purge protection, ARM template deployment enabled and operator-provisioned `pg-admin-password`, `db-password` and `django-secret-key`. `az.getSecret` in the parameter file emits an ARM reference; never supply plaintext to CI. The foundation identity needs template-deployment access and scoped role assignment permissions. The runtime gets only the latter two secrets and ACR pull. Give a distinct build principal push access only on this registry.
2. **Database bootstrap.** Through an approved temporary administrative process using the app integration network, initialize the non-admin `documents` login from `db-password`, give it ownership of the `documents` database and install `pg_trgm` there. Do not publish PostgreSQL, grant admin credentials to the app or add a public firewall exception. Verify private DNS resolution through the linked zone, certificate validation using the container CA bundle, migrations, seven-day PITR and an isolated restore. Native metrics send an operator email at 80% disk usage; no automatic growth or standby.
3. **Archives / `archive.bicep`.** Use dedicated primary and secondary groups and different custodian-controlled deployment principals. Secondary must use a **separate subscription**, in the same Entra tenant for runtime RBAC, without shared owner/deployment grants. Check inherited permissions and emergency recovery access. Match Hot/East US 2 and Cool/Central US to the examples. Use the foundation `runtimePrincipalId` (object ID), not client ID. Custodians need scoped custom-role definition, assignment and management-lock permissions. The runtime receives only blob read/write at `originals`. HTTPS endpoints are network reachable but private to authorized identities; shared keys and anonymous access are off.
4. **Irreversible approval, once per archive.** A group delete lock is **not** WORM. The template creates an **unlocked** container policy. Keep intake off. Each custodian must independently verify subscription, account, `containerId`, absence of append exceptions, client authority and retention of 2,557 days (covers seven calendar years). After separate explicit approval, lock that policy with its current ETag through the Azure immutability-policy lock operation, then re-read and verify `Locked`, duration and rejected overwrite/delete using synthetic data. Do not rerun policy creation after locking. Preserve both groups, policies, budgets, access and custodians through teardown; locked data remains billable.
5. **Inference / `model.bicep`.** Use another RG outside all hosting budgets. Confirm authorized GPT-5.4 mini version, lifecycle, US Data Zone availability in East US 2, pay-as-you-go `DataZoneStandard` capacity and managed-identity inference. Do not substitute another SKU/model or permit automatic upgrades. Record model usage and cost separately.
6. **Release / `app.bicep`.** Use the hosting group and same `prefix` and `vaultName`. Deploy `document-lab` by verified `sha256:` digest only. Use both archive `containerUrl` outputs and model `endpoint` and `deploymentName`. Restrict the release principal to referenced resource reads, subnet join, plan use, runtime assignment and site updates, without archive administration, secret reads or RBAC writes. Confirm managed-identity image pull, resolved Key Vault references, verified TLS, platform hostname, health and rollback with synthetic inputs. Keep `intakeEnabled=false` until both custodian attestations and all pilot gates pass.

**Costs:** verify USD billing and budget support, including notification delivery, in every hosting group. Monthly allocations are $90 hosting and $5 per archive. Actual and forecast alerts fire at 70/80/90% of *each* allocation. Use a monitored operator address in all three groups. They are delayed, not an aggregate or hard cap. Independently aggregate hosting projections across scopes for the $70 warning, $80 intake pause and $90 bulk-read restriction. Include transfer, Cool retrieval/minimum duration, ACR image retention, backups, registry, Key Vault, monitoring and CI; do not include inference. Verify remaining fixed commitments before resuming.

## Protected environment parameter contracts

Use ARM deployment parameter JSON, not literal Bicep syntax. Each ordinary input is a `{"value": ...}` member of `parameters`. The `.bicepparam` examples describe the same inputs. Do not copy a principal ID from another tenant. The following are **required** unless stated otherwise:

| Entry | Inputs | Outputs |
|---|---|---|
| `foundation` | `prefix` (3–20 lowercase letters/digits), `vaultName`, `pgAdminPassword` (reference only), `alertEmail`, `budgetStartDate` (`YYYY-MM-01`) | `registryName`, `registryLoginServer`, `runtimePrincipalId`, `runtimeClientId`, `appName`, `databaseHost` |
| `archive` (each custodian) | `accountName` (3–24 lowercase letters/digits), `tier` (`Hot` or `Cool`), `runtimePrincipalId`, `alertEmail`, `budgetStartDate` | `containerId`, `containerUrl` |
| `model` | `accountName` (custom subdomain), `runtimePrincipalId`, `capacity` (positive integer in deployment units), `modelVersion` | `endpoint` (`https://<accountName>.openai.azure.com/`), `deploymentName` (`gpt-5-4-mini`) |
| `app` | `prefix`, `vaultName`, `imageDigest` (`sha256:` plus 64 lowercase hex digits, supplied by release), `primaryUrl`, `secondaryUrl`, `openAiEndpoint`, `openAiDeployment`, optional Boolean `intakeEnabled` (default `false`) | `appName`, `hostname` |

Foundation password member (replace the resource ID; never resolve the reference on a runner):

```json
{
  "pgAdminPassword": {
    "reference": {
      "keyVault": {
        "id": "/subscriptions/<subscription>/resourceGroups/<hosting-group>/providers/Microsoft.KeyVault/vaults/<vault>"
      },
      "secretName": "pg-admin-password"
    }
  }
}
```

## One-time operator runbook

**Bootstrap before the first release.** The database subnet accepts only the integrated app subnet and PostgreSQL service subnet on 5432. A hosted Actions runner cannot bootstrap the database. Have an authorized database operator use an isolated, short-lived administration site on the same App Service plan, integrated with `<prefix>-vnet/app`, with public access disabled and an approved private console. Use a trusted administration image with `psql` 18 and current system CA certificates. Do not attach the production runtime identity. If that access path cannot be provided, stop rather than weaken networking. Use the operator's own time-limited vault access and a protected session with no transcription, password arguments or credential logging. Never put either password in SQL or shell history.

1. Confirm the `databaseHost` FQDN resolves to `10.84.1.0/27` there. Connect using `psql -X -W "host=<databaseHost> dbname=documents user=laboperator sslmode=verify-full sslrootcert=/etc/ssl/certs/ca-certificates.crt"` and enter the vault's `pg-admin-password` at the prompt. Check `\conninfo` and confirm this is a fresh database with no existing `documents` role. Stop and reconcile any prior bootstrap instead of resetting credentials.
2. In `psql` execute the following interactively. At `\password`, enter the **same** `db-password` value stored in the vault twice; `psql` generates a verifier client-side. The temporary membership permits the ownership transfer and is removed before commit.

```sql
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL password_encryption = 'scram-sha-256';
CREATE ROLE documents LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
\password documents
CREATE EXTENSION IF NOT EXISTS pg_trgm;
GRANT documents TO laboperator;
ALTER DATABASE documents OWNER TO documents;
REVOKE documents FROM laboperator;
COMMIT;
```

3. Reconnect with the same TLS options as `documents` using the vault's `db-password`. Verify `SELECT current_user, current_database(), has_schema_privilege('public', 'CREATE');` and `SELECT extversion FROM pg_extension WHERE extname = 'pg_trgm';`. Remove the temporary site, operator access and any console access grant before deploying the app. Confirm no admin secret is accessible to the runtime.

**Archive lock handoff.** The deployment identity must not perform the lock implicitly. Each custodian should inspect the container policy in Storage → Containers → `originals` → Access policy, or read `${containerId}/immutabilityPolicies/default?api-version=2024-01-01` in ARM. Stop if the scope, state or retention differs from the signed approval. For a newly approved `Unlocked` policy, use **Lock policy** or the ARM `POST ${containerId}/immutabilityPolicies/default/lock?api-version=2024-01-01` action with `If-Match` set to the exact current ETag. Do not retry on a changed ETag without renewed review. If already locked, only verify. Preserve the resource ID, resulting policy state, duration and independent approver in the change record; never include client content or credentials.
