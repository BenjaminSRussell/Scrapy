# Architecture Decision Records

An ADR records one significant decision: the context, what was decided, and what
follows from it. ADRs are append-only. To change a decision, write a new ADR that
supersedes the old one, and set the old one's status to `Superseded by ADR-NNNN`.

## When to write one

Write an ADR for a decision that is expensive to reverse or that contributors will keep
asking about. Examples: where configuration lives, table or topic contracts, choosing
a storage or messaging technology, cross-stage delivery semantics.

## How

1. Copy [`0000-template.md`](0000-template.md) to `NNNN-short-title.md`, using the next
   free number.
2. Fill it in, starting with status `Proposed`, and open a PR. It becomes `Accepted`
   when the PR merges.
3. Add it to the index below.

## Index

| ADR | Title | Status |
|-----|-------|--------|
| [0001](0001-config-yml-is-canonical.md) | `Scraping_project/config.yml` is the canonical configuration | Accepted |
| [0002](0002-edge-fetch-workers-post-to-kafka.md) | Edge fetch workers post to Kafka | Proposed |
| [0003](0003-delta-schema-registry.md) | Cross-repo Delta contracts live in `docs/contracts` | Proposed |
| [0004](0004-soft-delete-tombstones.md) | Retracted URLs are soft-deleted in place (`is_deleted`) | Proposed |
| [0004](0004-per-tenant-delta-prefix.md) | Per-tenant Delta paths are an opt-in directory prefix | Proposed |
| [0004](0004-keyless-cosign-for-release-images.md) | Release images are signed with keyless cosign | Proposed |
| [0004](0004-terraform-stub-not-pulumi.md) | Cloud stub is Terraform, not Pulumi | Proposed |
| [0004](0004-url-policy-yaml-and-redis.md) | URL allow/block is YAML plus a Redis overlay | Proposed |
| [0005](0005-kafka-schema-registry-stub.md) | Scraped-item schema ids use a local stub | Proposed |
| [0006](0006-kafka-consumer-groups-per-role.md) | Kafka consumer groups are per role | Proposed |
| [0007](0007-lake-tenant-id-column.md) | Nullable `tenant_id` on every lake table | Proposed |
