variable "guardrails" {
  description = "Per-drill limits within fixed ceilings; no execution is enabled by these declarations."
  type = object({
    max_targets          = number
    max_percentage       = number
    max_duration_seconds = number
  })
  default = {
    max_targets          = 1
    max_percentage       = 25
    max_duration_seconds = 120
  }
  nullable = false

  validation {
    condition = try(
      var.guardrails.max_targets >= 1 && var.guardrails.max_targets <= 3 && floor(var.guardrails.max_targets) == var.guardrails.max_targets &&
      var.guardrails.max_percentage >= 1 && var.guardrails.max_percentage <= 25 && floor(var.guardrails.max_percentage) == var.guardrails.max_percentage &&
      var.guardrails.max_duration_seconds >= 1 && var.guardrails.max_duration_seconds <= 300 && floor(var.guardrails.max_duration_seconds) == var.guardrails.max_duration_seconds,
      false
    )
    error_message = "Guardrail ceilings are 3 targets, 25 percent, and 300 seconds; all limits must be positive integers."
  }
}

locals {
  eligible_targets = {
    for id, drill in var.drills : id => sort([
      for alias, target in var.inventory : alias
      if target.service == drill.service && target.environment == drill.environment
    ])
  }
}

output "drill_catalog" {
  description = "Validated declarations for review. No executor, live admission, or fault injection is provided."
  value = {
    mode                = local.execution_mode
    execution_enabled   = false
    serial_only         = true
    requested_drill_ids = var.requested_drill_ids
    guardrails          = var.guardrails
    definitions = [for id in sort(keys(var.drills)) : {
      id                 = id
      service            = var.drills[id].service
      environment        = var.drills[id].environment
      kind               = var.drills[id].kind
      targets            = sort(var.drills[id].targets)
      population_count   = length(local.eligible_targets[id])
      target_count       = length(var.drills[id].targets)
      target_percentage  = length(local.eligible_targets[id]) > 0 ? 100 * length(var.drills[id].targets) / length(local.eligible_targets[id]) : null
      duration_seconds   = var.drills[id].duration_seconds
      hypothesis         = var.drills[id].hypothesis
      abort_reference    = var.drills[id].abort_reference
      rollback_reference = var.drills[id].rollback_reference
    }]
  }

  precondition {
    condition = try(alltrue([
      for id, drill in var.drills : alltrue([
        for alias in drill.targets :
        var.inventory[alias].service == drill.service && var.inventory[alias].environment == drill.environment
      ])
    ]), false)
    error_message = "Selected targets must exist and match the drill service and environment."
  }

  precondition {
    condition = try(alltrue([
      for id, drill in var.drills :
      length(drill.targets) <= var.guardrails.max_targets &&
      100 * length(drill.targets) <= var.guardrails.max_percentage * length(local.eligible_targets[id]) &&
      drill.duration_seconds <= var.guardrails.max_duration_seconds
    ]), false)
    error_message = "A drill exceeds its configured target-count, population-percentage, or duration limit."
  }

  precondition {
    condition     = try(alltrue([for id in var.requested_drill_ids : contains(keys(var.drills), id)]), false)
    error_message = "Every requested drill ID must exist in the validated catalog."
  }
}
