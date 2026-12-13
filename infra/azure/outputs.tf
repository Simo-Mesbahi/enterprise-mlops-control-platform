output "workspace" {
  value = azurerm_machine_learning_workspace.mlops.name
}

output "resource_group" {
  value = azurerm_resource_group.mlops.name
}

output "acr_login_server" {
  value = azurerm_container_registry.mlops.login_server
}

output "log_workspace" {
  value = azurerm_log_analytics_workspace.mlops.name
}
