# Establish a comparable scan performance baseline

Choose a stable source scope and record its inventory, effective connector
settings, worker capacity and whether the scan is fresh or unchanged. Compare
scans of equivalent scope and lifecycle state. A shorter scan with fewer
discovered objects is a different workload.

Read phase timings, provider request counts and application work alongside the
terminal inventory. Keep measurement output in the project's `test-results/`
directory. Use [Scan telemetry](scan-telemetry.md) to choose the counters and
[Unity Catalog scan performance](unity-catalog.md#monitor-and-tune-scans) for the
connector's execution design.
