resource "google_monitoring_notification_channel" "email" {
  project      = var.project_id
  display_name = "${local.name} on-call email"
  type         = "email"
  user_labels  = local.labels

  labels = {
    email_address = var.alert_email
  }

  depends_on = [google_project_service.this]
}

resource "google_monitoring_uptime_check_config" "readyz" {
  project      = var.project_id
  display_name = "${local.name}-readyz"
  timeout      = "10s"
  period       = "60s"
  user_labels  = local.labels

  http_check {
    path           = "/readyz"
    port           = 443
    use_ssl        = true
    validate_ssl   = true
    request_method = "GET"

    accepted_response_status_codes {
      status_class = "STATUS_CLASS_2XX"
    }
  }

  monitored_resource {
    type = "uptime_url"
    labels = {
      project_id = var.project_id
      host       = var.domain
    }
  }
}

locals {
  notify = [google_monitoring_notification_channel.email.id]

  # Metric threshold alerts: filter, threshold, duration.
  threshold_alerts = {
    sql-cpu = {
      name      = "Cloud SQL CPU above 80% for 10 minutes"
      filter    = "resource.type = \"cloudsql_database\" AND resource.labels.database_id = \"${var.project_id}:${google_sql_database_instance.this.name}\" AND metric.type = \"cloudsql.googleapis.com/database/cpu/utilization\""
      threshold = 0.8
      duration  = "600s"
    }
    sql-disk = {
      name      = "Cloud SQL disk above 80%"
      filter    = "resource.type = \"cloudsql_database\" AND resource.labels.database_id = \"${var.project_id}:${google_sql_database_instance.this.name}\" AND metric.type = \"cloudsql.googleapis.com/database/disk/utilization\""
      threshold = 0.8
      duration  = "300s"
    }
  }

  # App log lines that must page someone. Text only, never personal data.
  log_alerts = {
    reconciliation-mismatch      = "event=reconciliation_mismatch"
    deletion-verification-failed = "event=deletion_verification_failed"
  }
}

resource "google_monitoring_alert_policy" "uptime" {
  project      = var.project_id
  display_name = "${local.name}: /readyz failing"
  combiner     = "OR"
  user_labels  = local.labels

  notification_channels = local.notify

  conditions {
    display_name = "Uptime check failing"
    condition_threshold {
      filter          = "metric.type = \"monitoring.googleapis.com/uptime_check/check_passed\" AND metric.labels.check_id = \"${google_monitoring_uptime_check_config.readyz.uptime_check_id}\" AND resource.type = \"uptime_url\""
      comparison      = "COMPARISON_GT"
      threshold_value = 1
      duration        = "300s"

      aggregations {
        alignment_period     = "60s"
        per_series_aligner   = "ALIGN_NEXT_OLDER"
        cross_series_reducer = "REDUCE_COUNT_FALSE"
        group_by_fields      = ["resource.label.host"]
      }

      trigger {
        count = 1
      }
    }
  }
}

resource "google_monitoring_alert_policy" "threshold" {
  for_each = local.threshold_alerts

  project      = var.project_id
  display_name = "${local.name}: ${each.value.name}"
  combiner     = "OR"
  user_labels  = local.labels

  notification_channels = local.notify

  conditions {
    display_name = each.value.name
    condition_threshold {
      filter          = each.value.filter
      comparison      = "COMPARISON_GT"
      threshold_value = each.value.threshold
      duration        = each.value.duration

      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_MEAN"
      }
    }
  }
}

resource "google_monitoring_alert_policy" "vm_down" {
  project      = var.project_id
  display_name = "${local.name}: VM down"
  combiner     = "OR"
  user_labels  = local.labels

  notification_channels = local.notify

  conditions {
    display_name = "VM reports no uptime for 5 minutes"
    condition_absent {
      filter   = "resource.type = \"gce_instance\" AND resource.labels.instance_id = \"${google_compute_instance.web.instance_id}\" AND metric.type = \"compute.googleapis.com/instance/uptime\""
      duration = "300s"

      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_RATE"
      }
    }
  }
}

resource "google_logging_metric" "app_event" {
  for_each = local.log_alerts

  project = var.project_id
  name    = "${local.name}-${each.key}"
  filter  = "resource.type = \"gce_instance\" AND (textPayload:\"${each.value}\" OR jsonPayload.message:\"${each.value}\")"

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
  }

  depends_on = [google_project_service.this]
}

resource "google_monitoring_alert_policy" "app_event" {
  for_each = local.log_alerts

  project      = var.project_id
  display_name = "${local.name}: ${each.value}"
  combiner     = "OR"
  user_labels  = local.labels

  notification_channels = local.notify

  conditions {
    display_name = "Log line ${each.value}"
    condition_threshold {
      filter          = "resource.type = \"gce_instance\" AND metric.type = \"logging.googleapis.com/user/${google_logging_metric.app_event[each.key].name}\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"

      aggregations {
        alignment_period   = "300s"
        per_series_aligner = "ALIGN_SUM"
      }
    }
  }
}
