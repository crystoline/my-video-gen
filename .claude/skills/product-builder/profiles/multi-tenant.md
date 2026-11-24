# Multi-Tenant Concern Profile

Activate when multiple organizations, clients, businesses, or customers share the application.

## Tenant Model

Explicitly define:

- tenant identity;
- tenant resolution;
- tenant membership;
- tenant switching;
- tenant lifecycle;
- data-isolation strategy.

## Data Isolation

Every tenant-owned entity must have an enforceable isolation rule.

Possible strategies include:

- shared database/shared schema with tenant key;
- shared database/separate schema;
- separate database per tenant;
- hybrid/region-based models.

Document the selected model and rationale.

## Query Safety

Review:

- ORM filters/scopes;
- repository methods;
- background jobs;
- scheduled tasks;
- caching;
- search indexes;
- exports;
- admin/reporting queries.

Tenant context must not rely solely on frontend-supplied identifiers.

## Authorization

Check both:

1. user permission;
2. tenant ownership/context.

## Testing

Include explicit cross-tenant leakage tests for:

- reads;
- writes;
- updates;
- deletes;
- exports;
- search;
- background jobs;
- cache keys;
- object references.
