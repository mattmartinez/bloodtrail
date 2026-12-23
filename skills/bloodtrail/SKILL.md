---
name: bloodtrail
description: >-
  Diff baseline and incident log exports with bloodtrail when investigating
  service alerts, outages, deploy regressions, or Grafana, Loki, or journald logs.
---

# Bloodtrail incident triage

Use `bloodtrail` alongside raw log inspection for noisy services, deploy regressions, and multi-service cascades where ordering matters.

## When to skip bloodtrail

- Pod crash or OOM, use `kubectl describe` and `kubectl logs --previous`.
- Alert already names the exact error, query Grafana MCP directly.
- Latency, saturation, or slow CI builds, check metrics or `gh` job timings instead.

## Live Loki alerts

When the user names a service without local files, fetch equal-length windows and run `bloodtrail` via [btfetch](./scripts/btfetch).

```sh
	btfetch <service> --at <alert-time> [--ns <namespace>] [--before-deploy <time>] [--with <neighbor>]
```

Ask once for the alert time if the user did not supply one. `btfetch` uses `BLOODTRAIL_GRAFANA_URL` + `BLOODTRAIL_LOKI_UID` + `BLOODTRAIL_GRAFANA_TOKEN` (or `LOKI_ADDR`), counts lines before pulling, passes explicit `--baseline-secs` and `--incident-secs`, and prints the story card plus temp file paths. A 30-minute `btfetch` card covers only that window; for broad multi-hour or 24-hour questions, run a separate Loki range query before claiming zero errors over the full period.

## Local log files

When baseline and incident files already exist on disk, run both JSON receipts and the story card in one command using identical flags.

```sh
	out=$(mktemp) && bloodtrail --compact -b <baseline> -i <incident> > "$out" && echo "receipts=$out" && bloodtrail --format story -b <baseline> -i <incident>
```

## Procedure

1. Read `receipts.json` for counts, timestamps, service volumes, mismatches, and 1-indexed line pointers.
2. Inspect raw log lines (`sed -n '<start>,<end>p' <incident>`) for the main error stack, key omitted receipts, or fields hidden in stable logs. Never rely on receipts alone. If some requests still succeed after the change, count what separates them from the failures.
3. Treat matching totals as suggestive. Check trace IDs, request IDs, or adjacent line order before claiming a request-level link, and state the time window for any count you report.
4. Run `bloodtrail check --receipts <receipts.json> --claims <claims.json>` when asked to verify structured claims. Never call output "verified" or "root cause".

## Response format

1. Put the exact `bloodtrail --format story` output first, verbatim, in a plain code block. Never rewrite or reformat the card.
2. Below the card, write under 350 words covering likely fault location, evidence for and against citing receipt IDs inline, what remains unknown, and up to three next checks.
3. Use short file names with line numbers instead of repeating full paths. Skip HTML `<details>` tags.
4. Keep the initial reply focused on triage. Run deeper forensic counts only when the user asks.
