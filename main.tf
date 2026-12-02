locals {
  catalog_version = 1
  execution_mode  = "declaration_only"
}

output "catalog_metadata" {
  description = "Local declaration format; no fault injection or infrastructure execution is configured."
  value = {
    version           = local.catalog_version
    mode              = local.execution_mode
    execution_enabled = false
  }
}
