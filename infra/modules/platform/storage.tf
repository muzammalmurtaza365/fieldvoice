resource "google_storage_bucket" "recordings" {
  project                     = var.project_id
  name                        = "${local.name}-recordings-${local.project_number}"
  location                    = var.region
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  labels                      = local.labels

  versioning {
    enabled = false # an old version would outlive a deletion request
  }

  encryption {
    default_kms_key_name = google_kms_crypto_key.this["storage"].id
  }

  soft_delete_policy {
    retention_duration_seconds = 604800 # 7 days
  }

  lifecycle_rule {
    condition {
      age = var.recording_retention_days
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_kms_crypto_key_iam_member.this]

  lifecycle {
    prevent_destroy = true
  }
}

resource "google_storage_bucket" "exports" {
  project                     = var.project_id
  name                        = "${local.name}-exports-${local.project_number}"
  location                    = var.region
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  labels                      = local.labels

  versioning {
    enabled = false
  }

  encryption {
    default_kms_key_name = google_kms_crypto_key.this["storage"].id
  }

  soft_delete_policy {
    retention_duration_seconds = 604800
  }

  lifecycle_rule {
    condition {
      age = 7
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_kms_crypto_key_iam_member.this]

  lifecycle {
    prevent_destroy = true
  }
}

# Record of deletions kept outside the database, replayed after any restore
# (PLAN.md section 11, step 4). Holds opaque ids only, never personal data.
# The retention policy stops anyone, the app included, removing a record early.
resource "google_storage_bucket" "deletion_log" {
  project                     = var.project_id
  name                        = "${local.name}-deletion-log-${local.project_number}"
  location                    = var.region
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  labels                      = local.labels

  versioning {
    enabled = false
  }

  encryption {
    default_kms_key_name = google_kms_crypto_key.this["storage"].id
  }

  retention_policy {
    retention_period = var.deletion_log_retention_days * 86400
    # Locking is irreversible; the owner decides when to lock (see README).
    is_locked = false
  }

  lifecycle_rule {
    condition {
      age = var.deletion_log_retention_days + 30
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_kms_crypto_key_iam_member.this]

  lifecycle {
    prevent_destroy = true
  }
}
