---
name: bloodtrail
description: >-
  Diff baseline and incident log exports with bloodtrail when investigating
  outages, errors, regressions, or Grafana, Loki, or journald logs.
---

# Bloodtrail incident triage

Use `bloodtrail` alongside raw log inspection whenever you compare a healthy baseline log file against an incident log file.

## Procedure

1. Run both JSON receipts and the story card in one command using identical flags.

```sh
	out=$(mktemp) && bloodtrail --compact -b <baseline> -i <incident> > "$out" && echo "receipts=$out" && bloodtrail --format story -b <baseline> -i <incident>
```

2. Read the receipts file for counts, timestamps, service volumes, mismatches, and 1-indexed line pointers.
3. Inspect raw log lines (`sed -n '<start>,<end>p' <incident>`) for the main error stack, key omitted receipts, or fields hidden in stable logs. Never rely on receipts alone. If some requests still succeed after the change, count what separates them from the failures.
4. Treat matching totals as suggestive. Check trace IDs, request IDs, or adjacent line order before claiming a request-level link, and state the time window for any count you report.
5. Run `bloodtrail check --receipts "$out" --claims <claims.json>` when asked to verify structured claims. Never call output "verified" or "root cause".

## Response format

1. Put the exact `bloodtrail --format story` output first, verbatim, in a plain code block. Never rewrite or reformat the card.
2. Below the card, write under 350 words covering likely fault location, evidence for and against citing receipt IDs inline, what remains unknown, and up to three next checks.
3. Use short file names with line numbers instead of repeating full paths. Skip HTML `<details>` tags.
4. Keep the initial reply focused on triage. Run deeper forensic counts only when the user asks.
