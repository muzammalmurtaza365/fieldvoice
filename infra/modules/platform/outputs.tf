output "vm_external_ip" {
  description = "Static IP of the web VM; point the domain's A record here."
  value       = google_compute_address.web.address
}

output "vm_service_account_email" {
  description = "Service account the VM runs as."
  value       = google_service_account.vm.email
}

output "sql_connection_name" {
  description = "Cloud SQL connection name (project:region:instance)."
  value       = google_sql_database_instance.this.connection_name
}

output "sql_private_ip" {
  description = "Private IP of Cloud SQL, reachable only from the VPC."
  value       = google_sql_database_instance.this.private_ip_address
}

output "bucket_names" {
  description = "Cloud Storage buckets."
  value = {
    recordings   = google_storage_bucket.recordings.name
    exports      = google_storage_bucket.exports.name
    deletion_log = google_storage_bucket.deletion_log.name
  }
}

output "bigquery_dataset_ids" {
  description = "BigQuery datasets; tables inside them are created by migrations."
  value       = { for k, d in google_bigquery_dataset.this : k => d.dataset_id }
}

output "secret_ids" {
  description = "Secret Manager secrets to fill with gcloud secrets versions add."
  value       = { for k, s in google_secret_manager_secret.this : k => s.secret_id }
}

output "registry_url" {
  description = "Docker registry for the app images."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.this.repository_id}"
}
