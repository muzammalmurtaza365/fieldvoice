terraform {
  required_version = "~> 1.17.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 7.0"
    }
  }

  # The bucket is passed at init time: terraform init -backend-config="bucket=..."
  backend "gcs" {
    prefix = "fieldvoice/production"
  }
}

provider "google" {
  project = var.project_id
  region  = var.region

  default_labels = {
    app         = "fieldvoice"
    environment = "production"
  }
}

module "platform" {
  source = "../modules/platform"

  project_id  = var.project_id
  environment = "production"
  region      = var.region
  domain      = var.domain
  alert_email = var.alert_email

  machine_type           = "e2-standard-4"
  vm_deletion_protection = true

  sql_tier              = "db-custom-2-7680"
  sql_availability_type = "REGIONAL"
  sql_disk_size_gb      = 50

  db_password_version = var.db_password_version
}

output "platform" {
  description = "Addresses and names the deploy scripts need."
  value = {
    vm_external_ip           = module.platform.vm_external_ip
    vm_service_account_email = module.platform.vm_service_account_email
    sql_connection_name      = module.platform.sql_connection_name
    sql_private_ip           = module.platform.sql_private_ip
    bucket_names             = module.platform.bucket_names
    bigquery_dataset_ids     = module.platform.bigquery_dataset_ids
    secret_ids               = module.platform.secret_ids
    registry_url             = module.platform.registry_url
  }
}
