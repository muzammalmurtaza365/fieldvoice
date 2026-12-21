locals {
  name = "fieldvoice-${var.environment}"
  zone = coalesce(var.zone, "${var.region}-b")

  labels = {
    app         = "fieldvoice"
    environment = var.environment
  }
}

data "google_project" "this" {
  project_id = var.project_id
}
