# Phase 0 skeleton: enables the Google APIs the platform needs. Nothing here has been applied.
# Phase 3 adds the network, VM, Cloud SQL, buckets, BigQuery datasets and permissions.

locals {
  services = [
    "bigquery.googleapis.com",
    "cloudkms.googleapis.com",
    "compute.googleapis.com",
    "iam.googleapis.com",
    "secretmanager.googleapis.com",
    "sqladmin.googleapis.com",
    "storage.googleapis.com",
  ]
}

resource "google_project_service" "this" {
  for_each = toset(local.services)

  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}
