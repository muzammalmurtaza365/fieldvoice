variable "project_id" {
  description = "Google Cloud project for this environment."
  type        = string
}

# No default: the data region is an open decision in PLAN.md section 2.
variable "region" {
  description = "Region where participant data is stored."
  type        = string
}
