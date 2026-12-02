variable "inventory" {
  description = "Declared target aliases and their service/environment membership; no live discovery."
  type = map(object({
    service     = string
    environment = string
  }))
  default  = {}
  nullable = false

  validation {
    condition = try(alltrue([
      for alias, target in var.inventory :
      can(regex("^[a-z][a-z0-9-]{0,47}$", alias)) &&
      can(regex("^[a-z][a-z0-9-]{0,47}$", target.service)) &&
      contains(["sandbox", "staging"], target.environment)
    ]), false)
    error_message = "Inventory aliases/services must be canonical slugs and environments must be sandbox or staging."
  }
}

variable "drills" {
  description = "Individually bounded drill declarations, keyed by a stable drill ID."
  type = map(object({
    service            = string
    environment        = string
    kind               = string
    targets            = list(string)
    duration_seconds   = number
    hypothesis         = string
    abort_reference    = string
    rollback_reference = string
  }))
  default  = {}
  nullable = false

  validation {
    condition = try(alltrue([
      for id, drill in var.drills :
      can(regex("^[a-z][a-z0-9-]{0,47}$", id)) &&
      can(regex("^[a-z][a-z0-9-]{0,47}$", drill.service)) &&
      contains(["sandbox", "staging"], drill.environment) &&
      contains(["latency", "dependency_unavailable", "instance_unavailable"], drill.kind) &&
      length(drill.targets) > 0 && length(distinct(drill.targets)) == length(drill.targets) &&
      alltrue([for target in drill.targets : can(regex("^[a-z][a-z0-9-]{0,47}$", target))]) &&
      drill.duration_seconds >= 1 && drill.duration_seconds <= 300 && floor(drill.duration_seconds) == drill.duration_seconds &&
      length(trimspace(drill.hypothesis)) >= 10 && length(drill.hypothesis) <= 512 &&
      can(regex("^[a-z][a-z0-9-]{0,47}$", drill.abort_reference)) &&
      can(regex("^[a-z][a-z0-9-]{0,47}$", drill.rollback_reference))
    ]), false)
    error_message = "Drills require canonical IDs, nonproduction scope, supported kind, unique explicit targets, integer duration 1..300, hypothesis, and abort/rollback references."
  }
}

variable "requested_drill_ids" {
  description = "Optional selection for proposal review; at most one drill may be requested at a time."
  type        = list(string)
  default     = []
  nullable    = false

  validation {
    condition = try(
      length(var.requested_drill_ids) <= 1 &&
      alltrue([for id in var.requested_drill_ids : can(regex("^[a-z][a-z0-9-]{0,47}$", id))]),
      false
    )
    error_message = "Request at most one canonical drill ID; concurrent drill requests are rejected."
  }
}
