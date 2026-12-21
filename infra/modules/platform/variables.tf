variable "project_id" {
  description = "Google Cloud project for this environment."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "project_id must be a valid Google Cloud project id."
  }
}

variable "environment" {
  description = "Environment name, used in every resource name."
  type        = string

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be staging or production."
  }
}

variable "region" {
  description = "Region where participant data is stored (open decision, PLAN.md section 2)."
  type        = string

  validation {
    condition     = trimspace(var.region) != ""
    error_message = "region must not be empty."
  }
}

variable "zone" {
  description = "Zone for the VM. Defaults to <region>-b."
  type        = string
  default     = null
}

variable "domain" {
  description = "Public host name of the app, used by the uptime check (no scheme, no path)."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9.-]+\\.[a-z]{2,}$", var.domain))
    error_message = "domain must be a bare host name such as app.example.com."
  }
}

variable "alert_email" {
  description = "Email address that receives alerts."
  type        = string

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.alert_email))
    error_message = "alert_email must be an email address."
  }
}

variable "subnet_cidr" {
  description = "Primary range of the subnet."
  type        = string
  default     = "10.10.0.0/24"

  validation {
    condition     = can(cidrhost(var.subnet_cidr, 0))
    error_message = "subnet_cidr must be a valid CIDR range."
  }
}

variable "machine_type" {
  description = "Machine type of the web VM. It runs both blue and green slots during a deploy."
  type        = string
  default     = "e2-standard-2"

  validation {
    condition     = startswith(var.machine_type, "e2-")
    error_message = "machine_type must be an e2 machine type."
  }
}

variable "vm_image" {
  description = "Boot image of the web VM."
  type        = string
  default     = "debian-cloud/debian-12"
}

variable "vm_disk_size_gb" {
  description = "Boot disk size of the web VM, in GB. Holds images for both slots."
  type        = number
  default     = 50

  validation {
    condition     = var.vm_disk_size_gb >= 20 && var.vm_disk_size_gb <= 1000
    error_message = "vm_disk_size_gb must be between 20 and 1000."
  }
}

variable "vm_deletion_protection" {
  description = "Stop the web VM being deleted by mistake."
  type        = bool
  default     = true
}

variable "sql_tier" {
  description = "Cloud SQL machine tier (Enterprise edition)."
  type        = string
  default     = "db-custom-2-7680"
}

variable "sql_availability_type" {
  description = "ZONAL for a single instance, REGIONAL for a standby in a second zone."
  type        = string
  default     = "REGIONAL"

  validation {
    condition     = contains(["ZONAL", "REGIONAL"], var.sql_availability_type)
    error_message = "sql_availability_type must be ZONAL or REGIONAL."
  }
}

variable "sql_disk_size_gb" {
  description = "Initial Cloud SQL disk size in GB; it grows automatically."
  type        = number
  default     = 20

  validation {
    condition     = var.sql_disk_size_gb >= 10
    error_message = "sql_disk_size_gb must be at least 10."
  }
}

variable "db_password_version" {
  description = "Increase after adding a new db-password secret version, to push it to Cloud SQL."
  type        = number
  default     = 1

  validation {
    condition     = var.db_password_version >= 1 && floor(var.db_password_version) == var.db_password_version
    error_message = "db_password_version must be a positive whole number."
  }
}

variable "recording_retention_days" {
  description = "Days before a recording is deleted by the bucket lifecycle (PLAN.md section 2)."
  type        = number
  default     = 90

  validation {
    condition     = var.recording_retention_days >= 1 && var.recording_retention_days <= 3650
    error_message = "recording_retention_days must be between 1 and 3650."
  }
}

variable "deletion_log_retention_days" {
  description = "Days each deletion record is protected. Must outlive the 30 Cloud SQL backups, so a restore can always be replayed."
  type        = number
  default     = 60

  validation {
    condition     = var.deletion_log_retention_days >= 31 && var.deletion_log_retention_days <= 3650
    error_message = "deletion_log_retention_days must be between 31 and 3650."
  }
}
