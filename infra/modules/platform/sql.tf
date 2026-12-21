resource "google_sql_database_instance" "this" {
  project             = var.project_id
  name                = "${local.name}-pg"
  region              = var.region
  database_version    = "POSTGRES_18"
  encryption_key_name = google_kms_crypto_key.this["sql"].id
  deletion_protection = true

  settings {
    # Set explicitly: PostgreSQL 18 otherwise defaults to Enterprise Plus and its tiers.
    edition                     = "ENTERPRISE"
    tier                        = var.sql_tier
    availability_type           = var.sql_availability_type
    disk_type                   = "PD_SSD"
    disk_size                   = var.sql_disk_size_gb
    disk_autoresize             = true
    deletion_protection_enabled = true
    user_labels                 = local.labels

    ip_configuration {
      ipv4_enabled    = false
      private_network = google_compute_network.this.id
      ssl_mode        = "ENCRYPTED_ONLY"
    }

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
      start_time                     = "02:00"
      transaction_log_retention_days = 7

      backup_retention_settings {
        retained_backups = 30
        retention_unit   = "COUNT"
      }
    }

    maintenance_window {
      day          = 7 # Sunday
      hour         = 3 # UTC
      update_track = "stable"
    }

    insights_config {
      query_insights_enabled  = true
      record_application_tags = false
      record_client_address   = false
    }

    database_flags {
      name  = "log_min_duration_statement"
      value = "500"
    }

    # Parameters can contain answers or phone numbers; never write them to the logs.
    database_flags {
      name  = "log_parameter_max_length"
      value = "0"
    }

    database_flags {
      name  = "log_parameter_max_length_on_error"
      value = "0"
    }
  }

  depends_on = [
    google_service_networking_connection.this,
    google_kms_crypto_key_iam_member.this,
  ]

  lifecycle {
    prevent_destroy = true
  }
}

resource "google_sql_database" "this" {
  project  = var.project_id
  name     = "fieldvoice"
  instance = google_sql_database_instance.this.name
}

# The password is read from Secret Manager at apply time and sent write-only:
# it is never stored in Terraform state or in a saved plan.
ephemeral "google_secret_manager_secret_version" "db_password" {
  project = var.project_id
  secret  = google_secret_manager_secret.this["db-password"].secret_id
}

resource "google_sql_user" "app" {
  project  = var.project_id
  name     = "fieldvoice"
  instance = google_sql_database_instance.this.name

  password_wo = ephemeral.google_secret_manager_secret_version.db_password.secret_data
  # Bump after adding a new secret version to rotate the password.
  password_wo_version = var.db_password_version
}
