# Data Issue demo history and seed safety

The demo catalogue includes historical Data Issue versions so readers can
follow lifecycle transitions and quality assessments. The seed retains
immutable history and preserves existing issues across reruns. See
[Demo Data Issue seeds](demo-data-issue-seeds.md) for the supported scenarios
and [Data Quality consistency](data-quality-consistency-versioning.md) for
the application rules.

## Developer operation and safe legacy handling

See [the seed guide](demo-data-issue-seeds.md) for prerequisite order, explicit
database acknowledgement, dry-run, confirmation and verify-only commands.
Generation-1/2 cohorts are incompatible and fail before issue writes. Provision
a **different fresh isolated development/test database**, migrate to head and
reseed prerequisites. Do not edit old manifests, rewrite immutable history,
delete genuine developer records or add a duplicate namespace.

The narrow precision migration does not reconstruct missing history or recover
discarded fractions from existing records. Baseline/resume migration regression
checks preservation of old snapshots and timestamps. Do not downgrade a database
with fractional immutable revisions: the migration deliberately refuses it.
