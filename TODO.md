# Todo

This list tracks planned improvements after the accuracy, digest, `btfetch`, format coverage, and regression gate work. Items appear in priority order.

## Read metrics alongside logs

Logs alone miss most faults that happen without a rollout. On 60 public no-rollout incidents from RCAEval, logs named the faulty service first in 8 cases, while feeding metric samples into the prototype named it first in 37 cases.

- Design a joint ordering rule that combines change strength and onset time. Pure time order lets small early wobbles beat major faults that start seconds later. Filter changes that are small relative to each metric's system-wide range.
- Extend `btfetch` to pull a fixed per-service metric set through the same Grafana datasource proxy. Cover request rate, error rate, latency, CPU, memory, and pod restarts.
- Add a short mapping file that binds local Prometheus or Mimir metric names to those six signals.
- Keep expectations clear on added network delay, where metrics still miss over half of injected faults.

## Find the change point in one long log

Add a `bloodtrail scan <FILE>` subcommand for investigations without a separate baseline file.

- Find the timestamp where the most log patterns shift their rate, split the log there, and run the normal diff across both halves.
- Normalize pattern votes by each pattern's baseline burstiness and pool rare lines per service.
- Present the split point as an investigation hint only. Bursty healthy logs still trigger false alarms, so `scan` must never report an all-clear.

## Handle a full day of logs

Loading all parsed records into memory currently uses roughly two to six times the raw log size. A 5 GB day of logs would exceed 20 GB of memory.

- Stream baseline and incident files in two passes while keeping only template counts, timestamps, and bounded sample reservoirs in memory.
- Accept `.gz` compressed files directly.
- Accept piped standard input.
- Accept multiple `--incident` files in one invocation.

## Small cleanups

- Add a `--version` flag and keep `package.blood` synced with release tags.
- Clean up or expire temporary log directories that `btfetch` leaves in `/tmp`.

## Ideas for later

- Compare canary pods against stable pods by passing stable pod logs as the baseline and canary pod logs as the incident.
- Reuse template labels emitted by the OpenTelemetry Collector `drainprocessor` once that processor leaves alpha.

## Out of scope

- Long-term baseline pattern memory. Comparing five baselines instead of one barely reduced noise in testing.
- `.capsule` bundles, extra card layouts, cloud-specific log fetchers, and an MCP server.
