# Secret containers only. Values are added outside Terraform
# (gcloud secrets versions add), so they never enter state.
locals {
  secrets = toset([
    "anthropic-api-key",
    "blind-index-key",
    "db-password",
    "django-secret-key",
    "field-encryption-keys",
    "livekit-api-secret",
    "payout-provider-key",
    "telephony-key",
  ])
}

resource "google_secret_manager_secret" "this" {
  for_each = local.secrets

  project             = var.project_id
  secret_id           = "${local.name}-${each.value}"
  labels              = local.labels
  deletion_protection = true

  # Keep secrets in the data region.
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }

  depends_on = [google_project_service.this]
}
