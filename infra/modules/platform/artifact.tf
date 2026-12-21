resource "google_artifact_registry_repository" "this" {
  project                = var.project_id
  location               = var.region
  repository_id          = local.name
  description            = "FieldVoice container images (${var.environment})."
  format                 = "DOCKER"
  labels                 = local.labels
  cleanup_policy_dry_run = false

  # Keep the last 20 versions so any recent release can be rolled back to.
  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions {
      keep_count = 20
    }
  }

  cleanup_policies {
    id     = "delete-old"
    action = "DELETE"
    condition {
      tag_state  = "ANY"
      older_than = "2592000s" # 30 days; KEEP wins over DELETE
    }
  }

  depends_on = [google_project_service.this]
}
