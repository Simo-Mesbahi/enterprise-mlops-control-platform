# Cost management

The requested spending limit is zero. The public demo targets Cloudflare Pages within its free limits. Public GitHub Actions uses standard hosted runners. Azure spending is gated by explicit consent. Supabase Free has two active free projects across organizations owned or administered by the account, subject to the actual billing setup.

| Azure cost driver | Estimate basis |
| --- | --- |
| ACR Basic | About US$5/month for the registry, plus extra usage |
| App Service B1 Linux | Microsoft example US$13.14/month, plus dependent services |
| AKS Free | Cluster management has no fee. VM nodes, disks, network and monitoring are billed. Estimate these in the selected region. |
| Azure ML | Meter CPU/GPU job hours, endpoint compute, artifacts and dependent services. Shut down the test job or endpoint after measurement. |

The indicative App Service and ACR subtotal is approximately US$18/month using listed US example rates. Storage, monitoring, transfers, Azure ML jobs, tax and regional differences are additional. A complete regional estimate requires the chosen target, expected hours and storage/traffic volume.

[Microsoft Container Registry pricing](https://azure.microsoft.com/en-us/pricing/details/container-registry/) · [App Service for Linux pricing](https://azure.microsoft.com/en-us/pricing/details/app-service/linux/) · [Azure AKS tier documentation](https://learn.microsoft.com/en-us/azure/aks/free-standard-pricing-tiers) · [Supabase billing](https://supabase.com/docs/guides/platform/billing-on-supabase)
