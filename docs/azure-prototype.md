# Document Lab: Azure pilot operations

**Not a production service.** Start empty. One App Service B2 shares capacity between Gunicorn and a single PostgreSQL-backed worker. One B1ms database holds the catalog, OCR, grants, AP and review history, not original PDF bytes. No Paperless server, Redis, public registration, standby, guaranteed uptime or guaranteed metadata recovery. The customer must keep every PDF until a **Receipt** UUID appears. Save the receipt outside the app. Approval of a proposal is separate from upload acceptance.

## Budget and capacity

USD planning amounts for a long billing month, not a quote. Check the [Retail Prices API](https://prices.azure.com/api/retail/prices) again before provisioning. Verify the selected subscription supports each SKU, the selected Mini model version and US data processing. Stop if the estimate exceeds the ceiling or custody is not independent.

| Hosting item | Assumption | Monthly |
|---|---|---:|
| East US 2 Linux B2 | 744 hours at $0.034 | $25.30 |
| East US 2 PostgreSQL B1ms | 744 hours at $0.017 | $12.65 |
| PostgreSQL disk | 32 GB at $0.115 | $3.68 |
| ACR Basic | 31 days at $0.1666, rounded up | $5.17 |
| Original PDFs | 25 GB each Hot LRS East US 2 and Cool LRS Central US at $0.0184 and $0.010 | $0.71 |
| Usage allowance | bandwidth, reads, writes, manifests, backup overage, DNS, logs, vault, CI | $20.00 |
| **Estimated hosting** | | **$67.51** |
| **Reserve to $100** | | **$32.49** |

**Inference is extra and uncapped.** GPT-5.4 mini US Data Zone runs by default after grouping. An illustrative 1,000 pages at 3,500 input and 1,500 output tokens per page is $10.31 at $0.825 and $4.95 per million tokens respectively. Real totals depend on grouping, OCR, output and retries. Authorize sending page text before enabling processing. The app does not send PDF attachments. Do not upload client files during synthetic qualification.

## Release controls

1. Review the complete release including currently untracked AP modules, migration 0008, templates, tests and static assets. Do not publish local data. Require the `check` and `prototype` jobs and review of changes to workflows, deployment code and dependencies before merging to `main`. Verify a clean build from that exact revision. PR checks need no Azure login.
2. Get explicit authorization for the target subscription, billing, separate archive custody and operator access. Follow the [resource and bootstrap instructions](../infra/prototype/README.md). Use separate protected GitHub environments `prototype-foundation`, `prototype-archive-primary`, `prototype-archive-secondary`, `prototype-model` and `prototype-release`. Limit to `main`, require independent reviewers, prohibit self-approval and scope each Azure OIDC trust to its exact repository/environment subject. Do not use repository-wide cloud credentials. If approvals cannot be enforced, do not enable deployment.
3. Each environment needs `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP`, and `ARM_PARAMETERS` as **environment variables** in GitHub. The last is the inner ARM parameters object, with `value` wrappers or the documented Key Vault reference, not a full deployment document. Never store secret values there. Run `Prototype infrastructure` in preview mode, inspect, then apply the same reviewed commit and parameters. Foundation first; bootstrap the private database; use the runtime principal for both independently administered archives and the separate inference group. Never reapply an unlocked policy definition to a locked archive.
4. The release environment additionally needs `LAB_PREFIX`, the two `PRIMARY_CONTAINER_ID` and `SECONDARY_CONTAINER_ID` ARM resource IDs and the app parameter object (omit prefix, digest and intake flag). Grant the release identity ACR push on this registry, scoped site deployment rights, and **read only** account and policy metadata on both archives. No archive data, policy write, lock or role-management grants. Complete irreversible locking only under separate custodian approval. Validate each with synthetic files, including denial of overwrite/delete. Record approvals independently before setting `ARCHIVES_VERIFIED=true`.
5. Dispatch `Prototype release` with uploads **off**. It publishes a revision-tagged image or accepts a previously recorded digest. Startup serializes migrations, collects static files and starts both processes. `/health/` checks DB connectivity and identifies the expected digest and intake flag; it is not a worker or durability test. Verify the login page, PDF.js, TLS, model access, archive RBAC and startup logs without printing credentials. Restrict registry cleanup to reviewed obsolete releases; preserve the current and last known good digests.
6. Use an approved private operator console running the same release and settings on the integrated network, not a public web shell or hosted CI runner. Keep the operator process separate from the web entrypoint. Verify these commands first with synthetic data:

```text
python manage.py lab_budget --projected-usd 67.51 --resume
python manage.py pilot_account reviewer1
python manage.py model_usage
python manage.py reconcile_archive --pending
```

Use the actual aggregate projection, not the example, if higher. Provision only a test account initially. Enter a unique password interactively and hand it over out of band. Repeat the command to reset it, or append `--disable` to revoke access. Five active accounts maximum including administrators. Passwords only; login throttling is per web process and resets on restart. No automatic sharing: uploaders own their files and other users need explicit grants.

7. With only synthetic testers provisioned, enable `serve` on the same digest. The workflow checks both account locations, URLs, subscriptions and locked policies before enabling intake. Test native and scanned invoices, totals, rotation, split/merge, failed model retries, manual correction, AP, exports, an unauthorized second account, restart, rollback, budget pauses and recovery. Confirm both copies independently restore the exact original without DB access, and restore a separate PostgreSQL copy. Disable test accounts and only then authorize client access. Keep client intake closed if any gate fails. Synthetic uploads to locked containers also remain billable and cannot be erased early.

## Monitoring, failure and recovery

- **Budget:** review actual and forecast spend across hosting and both archive groups, excluding the inference group. Azure budgets notify; they do not stop charges. Feed the combined full-month projection into `lab_budget --projected-usd NUMBER` after billing updates. The local ledger increments usage estimates; it does not query the Azure bill. At $70 notify the operator, at $80 pause intake/background work, at $90 restrict downloads and exports. Missing or stale ledger blocks work. Review before `--resume` each UTC calendar month. Caps: 1,000 accepted/reserved pages per month, 25 billion cumulative original bytes, 100,000 authenticated requests, 5,000 downloads and 25 billion metered response bytes per month. Static and unauthenticated traffic, taxes, labor and support are not capped. Check disk, CPU credits, failed jobs, registry size and backup health. Do not delete archives to cut costs.
- **Model:** `model_usage --month YYYY-MM` reports tokens, estimates and unknown attempts. Compare against provider billing. Unconfirmed boundaries require user grouping. Pending work retries temporary failures; failed jobs can be retried from review or completed manually. Invalid or stale responses cannot auto-approve. Check lifecycle and requalify model changes on synthetic invoices.
- **No receipt:** retain the source. Check both accounts and the budget. Retry the same file as the same owner or run `python manage.py reconcile_archive UUID` on an unfinished reservation. Respect the attempt limit. Never fabricate receipts or delete partial copies. If storage is offline, stop intake and use the verified surviving copy for reads.
- **Restore:** pause intake. Isolate compromised identities or releases. For a known receipt run `python manage.py recover_archive secondary UUID DIRECTORY` using an existing protected directory and authorized managed identity; repeat with `primary` into a different directory. Verify the manifest and SHA-256 against the sender's copy. If receipts are unavailable, have custodians inventory UUID prefixes and manifests independently. Recover the database to a separate server via PITR, reconcile manifests, owner mappings and missing receipts before reopening; do not infer access from a reused numerical user ID. Regional loss may require reconstructing the catalog manually: database backups are local, and approvals, corrections and grants may be lost.
- **Rollback or shutdown:** rerun release with the compatible previous digest and `serve=false`. Verify the actual image and health before resuming. Do not reverse destructive schema changes blindly. If a release is unhealthy, explicitly stop the site or disable intake through authorized configuration. Stopping the site alone does not stop plan or database charges. Retire only disposable resources after an approved export and recovery rehearsal. Retain locked archives, access, receipts, budget monitoring and custodians for the full term.
