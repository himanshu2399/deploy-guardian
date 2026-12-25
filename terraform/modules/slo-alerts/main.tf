# SLO Alerts Module
# Creates Service Level Objectives (SLOs) and burn-rate alerts
# for steady-state monitoring after progressive delivery completes.

terraform {
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }
}

# Availability SLO: request success rate
resource "google_monitoring_slo" "availability" {
  project      = var.project_id
  service      = var.service_name
  slo_id       = "${var.service_name}-availability"
  display_name = "${var.service_name} - Availability SLO"

  # Target: 99% availability (1% error budget)
  goal = var.slo_target

  # 30-day rolling window
  rolling_period_days = var.rolling_window_days

  # Cloud Run request-based SLO
  request_based_sli {
    good_total_ratio {
      good_service_filter = join(" AND ", [
        "metric.type=\"run.googleapis.com/request_count\"",
        "resource.type=\"cloud_run_revision\"",
        "resource.label.service_name=\"${var.service_name}\"",
        "metric.label.response_code_class!=\"5xx\""
      ])

      total_service_filter = join(" AND ", [
        "metric.type=\"run.googleapis.com/request_count\"",
        "resource.type=\"cloud_run_revision\"",
        "resource.label.service_name=\"${var.service_name}\"",
      ])
    }
  }

  # If we can't retrieve 50% of expected data, alert
  # (prevents false alerts during maintenance / low traffic)
  user_labels = {
    "service" = var.service_name
    "env"     = var.env
    "type"    = "availability"
  }
}

# Latency SLO: p95 request latency under 500ms
resource "google_monitoring_slo" "latency" {
  project      = var.project_id
  service      = var.service_name
  slo_id       = "${var.service_name}-latency"
  display_name = "${var.service_name} - Latency SLO"

  # Target: p95 < 500ms
  goal = var.latency_slo_target

  # 30-day rolling window
  rolling_period_days = var.rolling_window_days

  # Distribution cut-based SLO (latency distribution)
  request_based_sli {
    distribution_cut {
      distribution_filter = join(" AND ", [
        "metric.type=\"run.googleapis.com/request_latencies\"",
        "resource.type=\"cloud_run_revision\"",
        "resource.label.service_name=\"${var.service_name}\"",
      ])

      range {
        min = 0
        max = var.latency_threshold_ms * 1000  # Convert ms to microseconds
      }
    }
  }

  user_labels = {
    "service" = var.service_name
    "env"     = var.env
    "type"    = "latency"
  }
}

# Fast burn alert (short window) — pages on-call
resource "google_monitoring_alert_policy" "fast_burn" {
  project      = var.project_id
  display_name = "${var.service_name} - Fast Burn Alert (30m)"
  combiner     = "OR"

  conditions {
    display_name = "Availability burn > 10x (30m)"
    condition_monitoring_query_language {
      query = <<-EOT
        fetch cloud_run_revision::run.googleapis.com/request_count
        | filter resource.service_name == '${var.service_name}'
        | align rate(1m)
        | group_by 5m, [value_request_count_aggregate: aggregate(value.request_count)]
        | {
            | filter metric.response_code_class == '5xx'
            | group_by [metric.response_code_class], [value_bad: aggregate(value_request_count_aggregate)]
          }
        | {
            | group_by [], [value_total: aggregate(value_request_count_aggregate)]
          }
        | join
        | value [value_bad_frac: value_bad / value_total]
        | every 5m
        | condition val() > ${1 - var.slo_target} * ${var.fast_burn_threshold}
      EOT
      duration = "0s"
      trigger {
        count = 1
      }
    }
  }

  alert_strategy {
    notification_rate_limit {
      period = "3600s"  # Max 1 alert per hour
    }
    auto_close = "21600s"  # Auto-close after 6 hours if resolved
  }

  user_labels = {
    "severity" = "critical"
    "service"  = var.service_name
    "env"      = var.env
    "rule"     = "fast-burn"
  }
}

# Slow burn alert (long window) — emails team
resource "google_monitoring_alert_policy" "slow_burn" {
  project      = var.project_id
  display_name = "${var.service_name} - Slow Burn Alert (6h)"
  combiner     = "OR"

  conditions {
    display_name = "Availability burn > 2x (6h)"
    condition_monitoring_query_language {
      query = <<-EOT
        fetch cloud_run_revision::run.googleapis.com/request_count
        | filter resource.service_name == '${var.service_name}'
        | align rate(5m)
        | group_by 30m, [value_request_count_aggregate: aggregate(value.request_count)]
        | {
            | filter metric.response_code_class == '5xx'
            | group_by [metric.response_code_class], [value_bad: aggregate(value_request_count_aggregate)]
          }
        | {
            | group_by [], [value_total: aggregate(value_request_count_aggregate)]
          }
        | join
        | value [value_bad_frac: value_bad / value_total]
        | every 30m
        | condition val() > ${1 - var.slo_target} * ${var.slow_burn_threshold}
      EOT
      duration = "0s"
      trigger {
        count = 1
      }
    }
  }

  alert_strategy {
    notification_rate_limit {
      period = "21600s"  # Max 1 alert per 6 hours
    }
    auto_close = "86400s"  # Auto-close after 24 hours
  }

  user_labels = {
    "severity" = "warning"
    "service"  = var.service_name
    "env"      = var.env
    "rule"     = "slow-burn"
  }
}