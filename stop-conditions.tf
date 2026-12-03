variable "stop_conditions" {
  description = "Bounded stop policies keyed by the drill abort_reference; policies do not connect monitors."
  type = map(object({
    service                     = string
    environment                 = string
    max_error_rate_percent      = number
    max_p95_latency_ms          = number
    max_unavailable_targets     = number
    max_observation_age_seconds = number
  }))
  default  = {}
  nullable = false

  validation {
    condition = try(alltrue([
      for id, policy in var.stop_conditions :
      can(regex("^[a-z][a-z0-9-]{0,47}$", id)) &&
      can(regex("^[a-z][a-z0-9-]{0,47}$", policy.service)) &&
      contains(["sandbox", "staging"], policy.environment) &&
      policy.max_error_rate_percent > 0 && policy.max_error_rate_percent <= 5 &&
      policy.max_p95_latency_ms >= 1 && policy.max_p95_latency_ms <= 2000 && floor(policy.max_p95_latency_ms) == policy.max_p95_latency_ms &&
      policy.max_unavailable_targets >= 1 && policy.max_unavailable_targets <= 3 && floor(policy.max_unavailable_targets) == policy.max_unavailable_targets &&
      policy.max_observation_age_seconds >= 1 && policy.max_observation_age_seconds <= 60 && floor(policy.max_observation_age_seconds) == policy.max_observation_age_seconds
    ]), false)
    error_message = "Stop policies require nonproduction scope and positive bounded thresholds: error rate <=5%, latency <=2000ms, unavailable targets <=3, freshness <=60s."
  }
}

variable "evaluation_time" {
  description = "Explicit RFC3339 evaluation instant; omission produces a stop decision."
  type        = string
  default     = null

  validation {
    condition     = var.evaluation_time == null ? true : can(timecmp(var.evaluation_time, var.evaluation_time)) && !endswith(var.evaluation_time, "-00:00")
    error_message = "Evaluation time must be an explicit RFC3339 timestamp with a known offset."
  }
}

variable "observations" {
  description = "Local observation snapshots keyed by drill ID, never fetched from live systems."
  type = map(object({
    service             = string
    environment         = string
    observed_at         = string
    started_at          = string
    error_rate_percent  = number
    p95_latency_ms      = number
    unavailable_targets = number
    monitor_healthy     = bool
    operator_stop       = bool
  }))
  default  = {}
  nullable = false

  validation {
    condition = try(alltrue([
      for id, observation in var.observations :
      can(regex("^[a-z][a-z0-9-]{0,47}$", id)) &&
      can(regex("^[a-z][a-z0-9-]{0,47}$", observation.service)) &&
      contains(["sandbox", "staging"], observation.environment) &&
      can(timecmp(observation.observed_at, observation.observed_at)) && !endswith(observation.observed_at, "-00:00") &&
      can(timecmp(observation.started_at, observation.started_at)) && !endswith(observation.started_at, "-00:00") &&
      observation.error_rate_percent >= 0 && observation.error_rate_percent <= 100 &&
      observation.p95_latency_ms >= 0 &&
      observation.unavailable_targets >= 0 && floor(observation.unavailable_targets) == observation.unavailable_targets &&
      observation.monitor_healthy != null && observation.operator_stop != null
    ]), false)
    error_message = "Observations require valid nonproduction scope, RFC3339 times with known offsets, nonnegative metrics, integer unavailable count, and explicit monitor/operator states."
  }
}

locals {
  policy_by_drill      = { for id, drill in var.drills : id => try(var.stop_conditions[drill.abort_reference], null) }
  observation_by_drill = { for id, drill in var.drills : id => try(var.observations[id], null) }
  stop_checks = {
    for id, drill in var.drills : id => {
      stop_policy_missing     = local.policy_by_drill[id] == null
      evaluation_time_missing = var.evaluation_time == null
      observation_missing     = local.observation_by_drill[id] == null
      observation_scope_mismatch = try(
        local.observation_by_drill[id].service != drill.service || local.observation_by_drill[id].environment != drill.environment,
        false
      )
      monitor_unhealthy = try(!local.observation_by_drill[id].monitor_healthy, false)
      operator_stop     = try(local.observation_by_drill[id].operator_stop, false)
      observation_future = try(
        timecmp(local.observation_by_drill[id].observed_at, var.evaluation_time) > 0,
        false
      )
      observation_stale = try(
        timecmp(local.observation_by_drill[id].observed_at, timeadd(var.evaluation_time, "-${local.policy_by_drill[id].max_observation_age_seconds}s")) < 0,
        false
      )
      start_time_future = try(
        timecmp(local.observation_by_drill[id].started_at, var.evaluation_time) > 0,
        false
      )
      observation_before_start = try(
        timecmp(local.observation_by_drill[id].observed_at, local.observation_by_drill[id].started_at) < 0,
        false
      )
      duration_limit = try(
        timecmp(var.evaluation_time, timeadd(local.observation_by_drill[id].started_at, "${drill.duration_seconds}s")) >= 0,
        false
      )
      error_rate_limit = try(local.observation_by_drill[id].error_rate_percent >= local.policy_by_drill[id].max_error_rate_percent, false)
      latency_limit    = try(local.observation_by_drill[id].p95_latency_ms >= local.policy_by_drill[id].max_p95_latency_ms, false)
      unavailability_limit = try(
        local.observation_by_drill[id].unavailable_targets >= local.policy_by_drill[id].max_unavailable_targets,
        false
      )
    }
  }
  stop_reasons = {
    for id, checks in local.stop_checks : id => sort([for reason, active in checks : reason if active])
  }
}
