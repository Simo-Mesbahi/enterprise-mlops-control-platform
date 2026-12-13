resource "azurerm_kubernetes_cluster" "serving" {
  count                     = var.deploy_aks ? 1 : 0
  name                      = format("%s-mlops-aks", var.prefix)
  location                  = var.location
  resource_group_name       = azurerm_resource_group.mlops.name
  dns_prefix                = format("%s-mlops", var.prefix)
  sku_tier                  = "Free"
  private_cluster_enabled   = true
  local_account_disabled    = true
  oidc_issuer_enabled       = true
  workload_identity_enabled = true

  default_node_pool {
    name                 = "system"
    vm_size              = "Standard_D2s_v5"
    node_count           = 1
    os_disk_size_gb      = 32
    auto_scaling_enabled = true
    min_count            = 1
    max_count            = 2
  }

  identity {
    type = "SystemAssigned"
  }

  azure_active_directory_role_based_access_control {
    tenant_id          = data.azurerm_client_config.current.tenant_id
    azure_rbac_enabled = true
  }

  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_data_plane  = "cilium"
  }

  oms_agent {
    log_analytics_workspace_id      = azurerm_log_analytics_workspace.mlops.id
    msi_auth_for_monitoring_enabled = true
  }
}

resource "azurerm_role_assignment" "aks_pull" {
  count                = var.deploy_aks ? 1 : 0
  principal_id         = azurerm_kubernetes_cluster.serving[0].kubelet_identity[0].object_id
  scope                = azurerm_container_registry.mlops.id
  role_definition_name = "AcrPull"
}

resource "azurerm_service_plan" "serving" {
  count               = var.deploy_app_service ? 1 : 0
  name                = format("%s-mlops-linux", var.prefix)
  location            = var.location
  resource_group_name = azurerm_resource_group.mlops.name
  os_type             = "Linux"
  sku_name            = "B1"
}

resource "azurerm_user_assigned_identity" "serving" {
  count               = var.deploy_app_service ? 1 : 0
  name                = format("%s-mlops-app", var.prefix)
  location            = var.location
  resource_group_name = azurerm_resource_group.mlops.name
}

resource "azurerm_role_assignment" "app_pull" {
  count                = var.deploy_app_service ? 1 : 0
  principal_id         = azurerm_user_assigned_identity.serving[0].principal_id
  scope                = azurerm_container_registry.mlops.id
  role_definition_name = "AcrPull"
}

resource "azurerm_role_assignment" "app_vault" {
  count                = var.deploy_app_service ? 1 : 0
  principal_id         = azurerm_user_assigned_identity.serving[0].principal_id
  scope                = azurerm_key_vault.mlops.id
  role_definition_name = "Key Vault Secrets User"
}

resource "azurerm_linux_web_app" "serving" {
  count                                          = var.deploy_app_service ? 1 : 0
  name                                           = format("%s-mlops-serving", var.prefix)
  location                                       = var.location
  resource_group_name                            = azurerm_resource_group.mlops.name
  service_plan_id                                = azurerm_service_plan.serving[0].id
  https_only                                     = true
  public_network_access_enabled                  = false
  ftp_publish_basic_authentication_enabled       = false
  webdeploy_publish_basic_authentication_enabled = false
  key_vault_reference_identity_id                = azurerm_user_assigned_identity.serving[0].id

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.serving[0].id]
  }

  app_settings = {
    WEBSITES_PORT  = "8000"
    MLOPS_READONLY = "1"
  }

  site_config {
    minimum_tls_version                           = "1.2"
    scm_minimum_tls_version                       = "1.2"
    ftps_state                                    = "Disabled"
    health_check_path                             = "/readyz"
    container_registry_use_managed_identity       = true
    container_registry_managed_identity_client_id = azurerm_user_assigned_identity.serving[0].client_id

    application_stack {
      docker_image_name   = var.serving_image
      docker_registry_url = format("https://%s", azurerm_container_registry.mlops.login_server)
    }
  }

  depends_on = [azurerm_role_assignment.app_pull, azurerm_role_assignment.app_vault]
}
