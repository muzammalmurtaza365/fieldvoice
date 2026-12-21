# Datasets only. Tables and views are created by the numbered BigQuery
# migrations (PLAN.md section 12), never by Terraform.
locals {
  datasets = {
    raw       = "fieldvoice_raw"
    reporting = "fieldvoice_reporting"
  }
}

resource "google_bigquery_dataset" "this" {
  for_each = local.datasets

  project                    = var.project_id
  dataset_id                 = each.value
  location                   = var.region
  description                = "FieldVoice ${each.key} dataset (${var.environment}). Tables are owned by migrations."
  max_time_travel_hours      = "48"
  delete_contents_on_destroy = false
  labels                     = local.labels

  default_encryption_configuration {
    kms_key_name = google_kms_crypto_key.this["bigquery"].id
  }

  depends_on = [
    google_project_service.this,
    google_kms_crypto_key_iam_member.this,
  ]

  lifecycle {
    prevent_destroy = true
  }
}
