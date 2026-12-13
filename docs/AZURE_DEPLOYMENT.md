# Azure deployment runbook

1. Confirm subscription, region and explicit budget. Obtain approved scopes for the dedicated resource group, managed identities, role assignments and existing private DNS.
2. Run offline formatting and provider schema validation. Verify a regional estimate and decide between the AKS and App Service target.
3. For an authorized deployment prepare Terraform inputs outside Git. Set cost_approved only for the approved budget and test window. Save and review the plan.
4. Configure private DNS connectivity and the operator path. Push an existing tested image pinned by digest to ACR. Stage the signed release snapshot and the credential reference before starting private inference.
5. Verify the workspace, CPU job, registry, managed identity, Monitor, readiness and inference inside the private network. Keep the observed job/endpoint evidence.
6. Destroy disposable resources through the same Terraform state after verification. Review deletion-protected resources, storage policies and residual charges.

No workflow applies this Terraform. Budget notifications do not cap usage automatically.
