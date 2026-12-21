locals {
  web_tag = "${local.name}-web"
}

resource "google_service_account" "vm" {
  project      = var.project_id
  account_id   = "${local.name}-vm"
  display_name = "FieldVoice ${var.environment} VM"
}

locals {
  vm_member = "serviceAccount:${google_service_account.vm.email}"

  vm_project_roles = toset([
    "roles/bigquery.jobUser",
    "roles/cloudsql.client",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
  ])
}

resource "google_project_iam_member" "vm" {
  for_each = local.vm_project_roles

  project = var.project_id
  role    = each.value
  member  = local.vm_member
}

resource "google_secret_manager_secret_iam_member" "vm" {
  for_each = google_secret_manager_secret.this

  project   = var.project_id
  secret_id = each.value.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = local.vm_member
}

resource "google_bigquery_dataset_iam_member" "vm" {
  for_each = google_bigquery_dataset.this

  project    = var.project_id
  dataset_id = each.value.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = local.vm_member
}

resource "google_storage_bucket_iam_member" "vm_object_admin" {
  for_each = {
    recordings = google_storage_bucket.recordings.name
    exports    = google_storage_bucket.exports.name
  }

  bucket = each.value
  role   = "roles/storage.objectAdmin"
  member = local.vm_member
}

# Append and read only: the app can never remove a deletion record.
resource "google_storage_bucket_iam_member" "vm_deletion_log" {
  for_each = toset(["roles/storage.objectCreator", "roles/storage.objectViewer"])

  bucket = google_storage_bucket.deletion_log.name
  role   = each.value
  member = local.vm_member
}

resource "google_artifact_registry_repository_iam_member" "vm" {
  project    = var.project_id
  location   = google_artifact_registry_repository.this.location
  repository = google_artifact_registry_repository.this.name
  role       = "roles/artifactregistry.reader"
  member     = local.vm_member
}

resource "google_compute_address" "web" {
  project = var.project_id
  name    = "${local.name}-web"
  region  = var.region
  labels  = local.labels

  depends_on = [google_project_service.this]
}

resource "google_compute_instance" "web" {
  project                   = var.project_id
  name                      = "${local.name}-web"
  zone                      = local.zone
  machine_type              = var.machine_type
  tags                      = [local.web_tag]
  labels                    = local.labels
  allow_stopping_for_update = true
  deletion_protection       = var.vm_deletion_protection

  boot_disk {
    kms_key_self_link = google_kms_crypto_key.this["disk"].id

    initialize_params {
      image  = var.vm_image
      size   = var.vm_disk_size_gb
      type   = "pd-balanced"
      labels = local.labels
    }
  }

  network_interface {
    subnetwork = google_compute_subnetwork.this.id

    access_config {
      nat_ip = google_compute_address.web.address
    }
  }

  service_account {
    email  = google_service_account.vm.email
    scopes = ["cloud-platform"] # access is limited by the IAM roles above
  }

  shielded_instance_config {
    enable_secure_boot          = true
    enable_vtpm                 = true
    enable_integrity_monitoring = true
  }

  metadata = {
    enable-oslogin         = "TRUE"
    block-project-ssh-keys = "TRUE"
  }

  metadata_startup_script = file("${path.module}/startup.sh")

  depends_on = [google_kms_crypto_key_iam_member.this]

  lifecycle {
    # The image family moves on; replacing the VM is a deliberate, separate change.
    ignore_changes = [boot_disk[0].initialize_params[0].image]
  }
}
