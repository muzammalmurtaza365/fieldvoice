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
}

module "platform" {
  source = "../modules/platform"

  project_id = var.project_id
}
