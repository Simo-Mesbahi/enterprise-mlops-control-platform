# Benchmark protocol

The initial held-out window runs from January 2022 to December 2023. The challenger uses January 2025 through October 2026. The baseline uses the last available observation. Both models predict one observation ahead.

The HTTP benchmark sends 200, 400 and 600 authenticated predictions at concurrency 1, 4 and 12 after warm-up. It measures latency, request rate, error count, process CPU and resident memory over the loopback interface. Acceptance criteria are p95 below or equal to 200 ms and at most 1% failed calls in each scenario. The evidence includes platform and workload parameters. Results are specific to the replay host.

The drift replay repeats a known injection with 12 shifted/control windows and records detection, false positives and samples to detection. Production delay is not inferred from that replay.
