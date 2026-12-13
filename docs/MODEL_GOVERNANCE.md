# Governance

| Principal | Permissions |
| --- | --- |
| Viewer | List models and infer on the deployed route |
| Reviewer | Review and approve versions, read the audit trail |
| Operator | Deploy, request an approved version, archive, roll back and read the audit trail |
| Administrator | Operator permissions plus metrics |
| Monitor | Scrape metrics |

The machine identity that registers a model cannot review the same version. Each transition captures its actor, time, reason, model and version in the same local transaction as the catalog change. The replay uses separate test principals. They represent the enforced roles, without asserting a real business approval.

The model card records data provenance, performance limits and the intended historical benchmark. Model coefficients and feature definitions are inspectable. Protected-class fairness and business pricing constraints require suitable labeled SteelPricing data.
