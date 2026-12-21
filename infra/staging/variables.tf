variable "project_id" {
  description = "Google Cloud project for this environment."
  type        = string
}

# No default: the data region is an open decision in PLAN.md section 2.
variable "region" {
  description = "Region where participant data is stored."
  type        = string
}

variable "domain" {
  description = "Public host name of the app, e.g. app.example.com."
  type        = string
}

variable "alert_email" {
  description = "Email address that receives alerts."
  type        = string
}

variable "db_password_version" {
  description = "Increase after adding a new db-password secret version, to rotate the Cloud SQL password."
  type        = number
  default     = 1
}
