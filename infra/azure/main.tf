resource "terraform_data" "budget_guard" {
  lifecycle {
    precondition {
      condition     = var.cost_approved
      error_message = "Azure resources incur charges. Explicit cost approval is required."
    }
    precondition {
      condition     = !(var.deploy_aks && var.deploy_app_service)
      error_message = "Select one smoke deployment target for this lab."
    }
    precondition {
      condition     = !var.deploy_app_service || var.serving_image != null
      error_message = "App Service needs an immutable ACR image reference."
    }
  }
}

resource "azurerm_resource_group" "mlops" {
  name       = format("%s-mlops-lab", var.prefix)
  location   = var.location
  tags       = { application = "enterprise-mlops", environment = "lab" }
  depends_on = [terraform_data.budget_guard]
}

resource "azurerm_consumption_budget_resource_group" "mlops" {
  name              = "monthly-mlops-lab"
  resource_group_id = azurerm_resource_group.mlops.id
  amount            = var.budget_amount
  time_grain        = "Monthly"

  time_period {
    start_date = var.budget_start_utc
  }

  notification {
    enabled        = true
    threshold      = 50
    operator       = "GreaterThanOrEqualTo"
    threshold_type = "Actual"
    contact_emails = [var.budget_email]
  }

  notification {
    enabled        = true
    threshold      = 90
    operator       = "GreaterThanOrEqualTo"
    threshold_type = "Forecasted"
    contact_emails = [var.budget_email]
  }
}

resource "azurerm_storage_account" "mlops" {
  name                            = format("%smlopsblob", var.prefix)
  resource_group_name             = azurerm_resource_group.mlops.name
  location                        = var.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  default_to_oauth_authentication = true

  blob_properties {
    delete_retention_policy {
      days = 7
    }
    container_delete_retention_policy {
      days = 7
    }
  }
}

resource "azurerm_container_registry" "mlops" {
  name                = format("%smlopsacr", var.prefix)
  resource_group_name = azurerm_resource_group.mlops.name
  location            = var.location
  sku                 = "Basic"
  admin_enabled       = false
}

resource "azurerm_log_analytics_workspace" "mlops" {
  name                = format("%s-mlops-logs", var.prefix)
  resource_group_name = azurerm_resource_group.mlops.name
  location            = var.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.1
}

resource "azurerm_application_insights" "mlops" {
  name                 = format("%s-mlops-insights", var.prefix)
  resource_group_name  = azurerm_resource_group.mlops.name
  location             = var.location
  application_type     = "web"
  workspace_id         = azurerm_log_analytics_workspace.mlops.id
  daily_data_cap_in_gb = 0.1
}

data "azurerm_client_config" "current" {}

resource "azurerm_key_vault" "mlops" {
  name                       = format("%s-mlops-kv", var.prefix)
  resource_group_name        = azurerm_resource_group.mlops.name
  location                   = var.location
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  soft_delete_retention_days = 7
  purge_protection_enabled   = true
}

resource "azurerm_user_assigned_identity" "workspace" {
  name                = format("%s-mlops-workspace", var.prefix)
  resource_group_name = azurerm_resource_group.mlops.name
  location            = var.location
}

locals {
  workspace_roles = {
    storage = { scope = azurerm_storage_account.mlops.id, role = "Storage Blob Data Contributor" }
    vault   = { scope = azurerm_key_vault.mlops.id, role = "Key Vault Administrator" }
    images  = { scope = azurerm_container_registry.mlops.id, role = "Contributor" }
  }
}

resource "azurerm_role_assignment" "workspace" {
  for_each             = local.workspace_roles
  principal_id         = azurerm_user_assigned_identity.workspace.principal_id
  scope                = each.value.scope
  role_definition_name = each.value.role
}

resource "azurerm_machine_learning_workspace" "mlops" {
  name                           = format("%s-mlops-aml", var.prefix)
  resource_group_name            = azurerm_resource_group.mlops.name
  location                       = var.location
  application_insights_id        = azurerm_application_insights.mlops.id
  key_vault_id                   = azurerm_key_vault.mlops.id
  storage_account_id             = azurerm_storage_account.mlops.id
  container_registry_id          = azurerm_container_registry.mlops.id
  primary_user_assigned_identity = azurerm_user_assigned_identity.workspace.id
  public_network_access_enabled  = false

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.workspace.id]
  }

  depends_on = [azurerm_role_assignment.workspace]
}

resource "azurerm_private_endpoint" "workspace" {
  count               = var.operator_subnet_id == null ? 0 : 1
  name                = format("%s-mlops-workspace-pe", var.prefix)
  resource_group_name = azurerm_resource_group.mlops.name
  location            = var.location
  subnet_id           = var.operator_subnet_id

  private_service_connection {
    name                           = "workspace"
    is_manual_connection           = false
    private_connection_resource_id = azurerm_machine_learning_workspace.mlops.id
    subresource_names              = ["amlworkspace"]
  }
}
