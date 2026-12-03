variable "fault_parameters" {
  description = "Kind-specific bounded parameters for each drill; unused optional fields must remain null."
  type = map(object({
    latency_ms         = optional(number)
    failure_percentage = optional(number)
  }))
  default  = {}
  nullable = false

  validation {
    condition = try(alltrue([
      for id, parameters in var.fault_parameters :
      can(regex("^[a-z][a-z0-9-]{0,47}$", id)) &&
      (parameters.latency_ms == null ? true : parameters.latency_ms >= 1 && parameters.latency_ms <= 500 && floor(parameters.latency_ms) == parameters.latency_ms) &&
      (parameters.failure_percentage == null ? true : parameters.failure_percentage >= 1 && parameters.failure_percentage <= 10 && floor(parameters.failure_percentage) == parameters.failure_percentage)
    ]), false)
    error_message = "Fault parameters require canonical IDs, integer latency 1..500ms, and integer failure percentage 1..10 when supplied."
  }
}

output "experiment_templates" {
  description = "Bounded non-executing fault templates with stateless, fail-closed snapshot stop decisions."
  value = [for id in sort(keys(var.drills)) : {
    id                 = id
    requested          = contains(var.requested_drill_ids, id)
    execution_enabled  = false
    mode               = local.execution_mode
    service            = var.drills[id].service
    environment        = var.drills[id].environment
    kind               = var.drills[id].kind
    targets            = sort(var.drills[id].targets)
    duration_seconds   = var.drills[id].duration_seconds
    parameters         = try(var.fault_parameters[id], null)
    rollback_reference = var.drills[id].rollback_reference
    stop_policy_id     = var.drills[id].abort_reference
    stop_policy        = local.policy_by_drill[id]
    stop_logic         = "any_condition"
    stop_evaluation = {
      evaluation_time = var.evaluation_time
      observation     = local.observation_by_drill[id]
      stop_required   = length(local.stop_reasons[id]) > 0
      reasons         = local.stop_reasons[id]
    }
  }]

  precondition {
    condition = try(
      toset(keys(var.fault_parameters)) == toset(keys(var.drills)) &&
      alltrue([
        for id, drill in var.drills :
        drill.kind == "latency" ? var.fault_parameters[id].latency_ms != null && var.fault_parameters[id].failure_percentage == null : (
          drill.kind == "dependency_unavailable" ? var.fault_parameters[id].failure_percentage != null && var.fault_parameters[id].latency_ms == null : (
            drill.kind == "instance_unavailable" && var.fault_parameters[id].latency_ms == null && var.fault_parameters[id].failure_percentage == null
          )
        )
      ]),
      false
    )
    error_message = "Every drill needs exactly one matching fault parameter entry; parameters must match its kind."
  }

  precondition {
    condition = try(alltrue([
      for id, drill in var.drills :
      local.policy_by_drill[id].service == drill.service && local.policy_by_drill[id].environment == drill.environment
    ]), false)
    error_message = "Every drill abort_reference must resolve to a stop policy with matching service and environment."
  }

  precondition {
    condition     = alltrue([for id in keys(var.observations) : contains(keys(var.drills), id)])
    error_message = "Every observation must identify an existing drill."
  }
}
