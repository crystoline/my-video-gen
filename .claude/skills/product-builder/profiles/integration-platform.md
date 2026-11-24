# Integration Platform Concern Profile

Activate when the product connects external systems, manages integrations, runs integration workflows, or monitors third-party connectivity.

## Integration Definition

For each integration define:

- provider/system;
- purpose;
- authentication;
- credentials/secrets;
- endpoints;
- request/response contracts;
- rate limits;
- timeout;
- retries;
- error mapping;
- health checks;
- webhook/event model.

## Credential Management

Require:

- secure storage;
- encryption at rest where supported;
- least-privilege access;
- rotation support;
- audit trail;
- masking in logs/UI.

## Execution Reliability

Review:

- idempotency;
- retries/backoff;
- circuit breaking where appropriate;
- dead-letter handling;
- duplicate events;
- ordering requirements;
- partial failure;
- resumability.

## Observability

Capture:

- integration health;
- latency;
- error rates;
- last successful operation;
- credential failures;
- provider downtime;
- retry counts.

## Testing

Support as appropriate:

- mocks/stubs;
- sandbox providers;
- contract tests;
- recorded fixtures;
- scheduled health checks;
- integration test suites.

## Extensibility

When adding connectors/providers, prefer a consistent adapter/driver contract only when multiple implementations justify the abstraction.
