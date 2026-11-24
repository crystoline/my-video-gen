# High-Volume Concern Profile

Activate when throughput, concurrency, burst traffic, or large datasets materially affect design.

## Capacity Assumptions

Record:

- average requests/transactions per second;
- peak requests/transactions per second;
- burst behavior;
- daily volume;
- growth assumption;
- payload sizes;
- retention period.

Do not optimize for unspecified extreme scale.

## Concurrency

Review:

- race conditions;
- locking;
- transaction boundaries;
- duplicate work;
- idempotency;
- queue ordering;
- retry storms;
- hot rows/keys.

## Data

Review:

- indexing;
- pagination;
- archival;
- partitioning only when justified;
- batch processing;
- query plans for hot paths.

## Background Processing

Define:

- queue topology;
- concurrency;
- retry/backoff;
- dead-letter handling;
- poison messages;
- idempotent consumers.

## Observability

Track where relevant:

- throughput;
- latency percentiles;
- queue depth;
- consumer lag;
- error rate;
- retry rate;
- database saturation;
- cache hit rate.

## Testing

Include load/performance tests for the critical path when scale is a material requirement.
