variable "recovery_schedules" {
  description = "Offline serial recovery proposals keyed by existing drill ID; no scheduler or executor."
  type = map(object({
    source_region            = string
    recovery_region          = string
    recovery_timeout_seconds = number
    rollback_timeout_seconds = number
  }))
  default  = {}
  nullable = false

  validation {
    condition = try(alltrue([
      for id, schedule in var.recovery_schedules :
      can(regex("^[a-z][a-z0-9-]{0,47}$", id)) &&
      can(regex("^[a-z][a-z0-9-]{0,47}$", schedule.source_region)) &&
      can(regex("^[a-z][a-z0-9-]{0,47}$", schedule.recovery_region)) &&
      schedule.source_region != schedule.recovery_region &&
      schedule.recovery_timeout_seconds >= 1 && schedule.recovery_timeout_seconds <= 300 &&
      floor(schedule.recovery_timeout_seconds) == schedule.recovery_timeout_seconds &&
      schedule.rollback_timeout_seconds >= 1 && schedule.rollback_timeout_seconds <= 300 &&
      floor(schedule.rollback_timeout_seconds) == schedule.rollback_timeout_seconds
    ]), false)
    error_message = "Recovery proposals require distinct canonical region aliases and integer time budgets of 1..300 seconds."
  }
}

output "recovery_schedule" {
  description = "Review-only proposals. Each definition is a Python simulator input; requests do not execute drills."
  value = {
    mode                = "simulation_only"
    execution_enabled   = false
    serial_only         = true
    requested_drill_ids = [for id in var.requested_drill_ids : id if contains(keys(var.recovery_schedules), id)]
    definitions = { for id, schedule in var.recovery_schedules : id => {
      drill_id                 = id
      service                  = try(var.drills[id].service, null)
      environment              = try(var.drills[id].environment, null)
      targets                  = try(sort(var.drills[id].targets), [])
      duration_seconds         = try(var.drills[id].duration_seconds, null)
      rollback_reference       = try(var.drills[id].rollback_reference, null)
      source_region            = schedule.source_region
      recovery_region          = schedule.recovery_region
      recovery_timeout_seconds = schedule.recovery_timeout_seconds
      rollback_timeout_seconds = schedule.rollback_timeout_seconds
      mode                     = "simulation_only"
      execution_enabled        = false
    } }
  }

  precondition {
    condition = try(alltrue([
      for id, schedule in var.recovery_schedules :
      schedule.recovery_timeout_seconds <= var.drills[id].duration_seconds
    ]), false)
    error_message = "Every recovery proposal must bind an existing drill and fit its declared duration."
  }
}
