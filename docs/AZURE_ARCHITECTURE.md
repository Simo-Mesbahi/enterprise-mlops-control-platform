# Azure architecture

| Component | Terraform or operating scope | Live Azure verification |
| --- | --- | --- |
| Azure Machine Learning | Private workspace, assigned identity and optional workspace private endpoint | Pending |
| ACR | Basic registry with administrator user disabled | Pending |
| AKS | Optional private test cluster with Cilium, Azure RBAC, ACR pull and Monitor | Pending |
| App Service | Optional alternative Linux B1 application with managed identity and private access | Pending |
| Blob Storage | Standard LRS with public blob access disabled and soft deletion | Pending |
| Key Vault | RBAC and purge protection | Pending |
| Azure Monitor | Log Analytics and Application Insights with daily caps | Pending |
| Azure Budgets | Monthly scoped actual and forecast notifications | Pending |

Provision one serving target at a time. The workspace's managed identity roles are scoped to this lab's resources. Private DNS links and network routes depend on the target subscription and operator VNet. Azure ML compute, environment, training jobs, model publication and managed endpoints are staged follow-up deployment work. The preferred first runtime validation uses a short CPU training job and a locally verified model export.
