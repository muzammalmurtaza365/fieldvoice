resource "google_kms_key_ring" "this" {
  project  = var.project_id
  name     = local.name
  location = var.region

  depends_on = [google_project_service.this]

  # A key ring cannot be deleted in Google Cloud; destroying it only orphans it.
  lifecycle {
    prevent_destroy = true
  }
}

locals {
  kms_keys = toset(["sql", "storage", "bigquery", "disk"])
}

resource "google_kms_crypto_key" "this" {
  for_each = local.kms_keys

  name            = "${local.name}-${each.value}"
  key_ring        = google_kms_key_ring.this.id
  rotation_period = "7776000s" # 90 days
  labels          = local.labels

  # Destroying a key makes everything encrypted with it unreadable, backups included.
  lifecycle {
    prevent_destroy = true
  }
}

# Google-managed service agents that encrypt data on our behalf.
data "google_storage_project_service_account" "this" {
  project = var.project_id
}

data "google_bigquery_default_service_account" "this" {
  project = var.project_id
}

locals {
  project_number = data.google_project.this.number

  kms_users = {
    sql      = "serviceAccount:service-${local.project_number}@gcp-sa-cloud-sql.iam.gserviceaccount.com"
    storage  = "serviceAccount:${data.google_storage_project_service_account.this.email_address}"
    bigquery = "serviceAccount:${data.google_bigquery_default_service_account.this.email}"
    disk     = "serviceAccount:service-${local.project_number}@compute-system.iam.gserviceaccount.com"
  }
}

resource "google_kms_crypto_key_iam_member" "this" {
  for_each = local.kms_users

  crypto_key_id = google_kms_crypto_key.this[each.key].id
  role          = "roles/cloudkms.cryptoKeyEncrypterDecrypter"
  member        = each.value
}
