# Infrastructure (Terraform)

**Nothing here has been applied.** No Google Cloud project exists yet; the data region is an open decision (PLAN.md section 2).

`modules/platform` holds one environment; `staging/` and `production/` call it with their own sizes, project and state.

**Terraform owns:** APIs, VPC, subnet, private services access, Cloud NAT, firewall, the web VM and its static IP, the VM service account and its least-privilege roles, Cloud SQL (PostgreSQL 18, private IP only, PITR, 30 backups), the recordings, exports and deletion-log buckets, the BigQuery datasets, KMS keys, Secret Manager secrets (containers), Artifact Registry, alerts and the uptime check.

**Terraform does not own:**
- BigQuery tables and views: the numbered BigQuery migrations create them (PLAN.md section 12).
- The live blue/green slot: the nginx config on the VM is the only record of it.
- Secret values: added with `gcloud secrets versions add`, so they never enter state. The Cloud SQL password is read from Secret Manager at apply time as an ephemeral value and sent write-only.
- The app deploy itself: `deploy/` does that over SSH through IAP.

## First apply (per environment)

1. Create the project and a state bucket with versioning on: `gcloud storage buckets create gs://BUCKET --location=REGION --uniform-bucket-level-access && gcloud storage buckets update gs://BUCKET --versioning`.
2. Create the Cloud SQL service agent (CMEK needs it before the instance exists): `gcloud beta services identity create --service=sqladmin.googleapis.com --project=PROJECT`.
3. `cp terraform.tfvars.example terraform.tfvars` and fill it in (`*.tfvars` is git-ignored).
4. `terraform init -backend-config="bucket=BUCKET"`
5. Create the secrets first, then add every value: `terraform plan -target=module.platform.google_secret_manager_secret.this -out=plan.tfplan && terraform apply plan.tfplan`, then `gcloud secrets versions add fieldvoice-ENV-db-password --data-file=-` (and the others).
6. Full apply with a reviewed, saved plan: `terraform plan -out=plan.tfplan`, have the owner review it, then `terraform apply plan.tfplan`. The reviewed plan is the one applied.

## Changes

- Every change goes through `plan -out` and owner review (PLAN.md section 12). CI only runs `fmt`, `init -backend=false` and `validate`.
- Rotate the DB password: add a secret version, raise `db_password_version`, plan, apply.
- SQL instance, buckets, datasets and keys have `prevent_destroy`; Cloud SQL and the VM also have deletion protection.
- The deletion-log bucket's retention policy is **not locked**. Locking is irreversible; the owner decides when.

## Decisions for the owner

- Data region (blocks everything). Staging is ZONAL, production REGIONAL; sizes are in each `main.tf`.
- Alert email and domain; DNS A record pointing at the `vm_external_ip` output.
