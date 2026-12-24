---
name: bloodtrail
description: >-
  Diff baseline and incident log exports with bloodtrail when investigating
  service alerts, outages, deploy regressions, or Grafana, Loki, or journald logs.
---

# Bloodtrail incident triage

Run `bloodtrail` silently as your evidence step for noisy services, deploy regressions, and multi-service cascades where ordering matters. Your concise plain-English reply is what the user reads.

## When to skip bloodtrail

- Pod crash or OOM, use `kubectl describe` and `kubectl logs --previous`.
- Alert already names the exact error, query Grafana or CloudWatch directly.
- Latency, saturation, or slow builds, check metrics, traces, or job timings instead.

## Live Loki alerts

When the user names a service without local files, fetch equal-length windows and run `bloodtrail` via [btfetch](./scripts/btfetch).

```sh
	btfetch <service> --at <alert-time> [--ns <namespace>] [--before-deploy <time>] [--with <neighbor>]
```

Ask once for the alert time if the user did not supply one. `btfetch` reads `BLOODTRAIL_GRAFANA_URL`, `BLOODTRAIL_LOKI_UID`, and `BLOODTRAIL_GRAFANA_TOKEN` (or `LOKI_ADDR`), checks line counts before pulling, passes explicit window durations, and writes `receipts.json` sorted chronologically. A 30-minute `btfetch` run covers only that window; for broad multi-hour or 24-hour questions, scan the full range first before claiming zero errors.

## Local log files

When baseline and incident files already exist on disk, run compact timeline-ordered JSON receipts.

```sh
	out=$(mktemp) && bloodtrail --compact --timeline -b <baseline> -i <incident> > "$out" && echo "receipts=$out"
```

## Procedure

1. Check `summary.status` and exit code first. Exit `3` (`no_data`, `unrecognized_format`, or `partial_window`) means coverage is incomplete; never tell the user nothing changed when `summary.status` is not `ok`.
2. Start with `summary.first_changed_id` and `summary.earliest_changed_ids` before looking at the loudest error group. The loudest group is often the downstream victim.
3. Inspect raw log lines (`sed -n '<start>,<end>p' <incident>`) for the main stack trace, key omitted groups, or fields hidden in stable logs. Never rely on receipts alone. If some requests still succeed after the change, count what separates them from the failures.
4. Treat matching totals as suggestive. Check trace IDs, request IDs, or adjacent line order before claiming a request-level link, and state the time window for any count you report.
5. Run `bloodtrail check --receipts <receipts.json> --claims <claims.json>` only when asked to verify structured claims. Never call output "verified" or "root cause".

## Response format

1. Do not paste the `bloodtrail --format story` card unless the user explicitly asks for it.
2. Keep the initial reply under 150 words in plain English. Lead with what changed first, the main failure and counts versus baseline, and the next check.
3. Convert timestamps to US Central time (`CT`). Omit receipt IDs (`N1`, `Q1`), temp file paths (`/var/folders/...`), Drain wildcards (`<NUM>`, `<*>`), and HTML `<details>` tags.
4. End with one short scope line stating what was checked (window length and service count), what was not checked (deploys, metrics, traces), and short evidence line pointers (for example `inc.ndjson L483, L815`).
5. Run deeper forensic breakdowns only when the user asks.
