# bloodtrail

Fast, offline baseline-vs-incident log diffing and structured citation checking, written in pure [Blood](https://github.com/anomalyco/blood).

Point `bloodtrail` at one or more healthy baseline log files and an incident log file. It folds noisy log lines jointly across all windows, surfaces what is **new**, **surged**, or **quiet** with exact line pointers back to the raw files, and checks structured AI incident claims for broken citations and omitted anomalies.

> **Pre-alpha toolchain note:** Built on Blood `0.0.20` (std-only, zero FFI, zero network calls). It operates strictly on local files and does not use Blood's unaudited TLS or crypto packages.

## What it does

- **Reads real log shapes:** Loki JSONL (including JSON-wrapped `line`), structured OTel/app JSONL, `journalctl -o json`, and plain-text fallback with multi-line stack trace joining.
- **Structured-first + joint Drain mining:** Groups by `service`, `level`, `event`, `error_type`, `status_code`, and top app stack frame first, then mines message templates jointly across baseline and incident windows in two passes so both windows map to identical templates.
- **Rate-normalized multi-baseline diff:** Compares rates per minute (not raw counts) across one or more `--baseline` files and reports `baseline_agreement` (e.g. `2/2`).
- **Silence caveat guard:** Flags vanished services (`service_zero_logs_check_collector_or_replicas`) so a dropped log collector or scaled-down deployment isn't blindly blamed as an app crash.
- **Raw line receipts:** Every group (`N1..`, `S1..`, `Q1..`) includes exact 1-indexed line numbers, timestamps, pods, trace IDs, and excerpts so you (or a coding agent) can inspect raw fields directly with `jq` or `rg`.
- **Citation & omission checker (`bloodtrail check`):** Validates structured JSON claims against `receipts.json`, renders an exact timeline from receipts, and lists every high-ranked anomaly the story did not mention. Status is `citations_checked` or `citations_failed` (never "verified", because citation accuracy is not root-cause truth).

## Build and test

Requires [Blood `0.0.20`](https://github.com/anomalyco/blood/releases) and Clang 16+.

```sh
export PATH="$HOME/.blood/bin:$PATH"
blood check --all-errors
blood test
blood lint
blood build --release -o ./bloodtrail
```

Release binary size on Linux `x86_64`: ~659 KB, zero runtime dependencies.

## Usage

### Diff baseline vs incident logs

```sh
./bloodtrail \
  --baseline pre_deploy.ndjson \
  --baseline yesterday.ndjson \
  --incident outage.ndjson \
  > receipts.json
```

Useful flags:

| Flag | Default | Purpose |
|---|---|---|
| `-b, --baseline <FILE>` | required | Baseline NDJSON/log file (repeatable) |
| `-i, --incident <FILE>` | required | Incident NDJSON/log file |
| `--top <N>` | `40` | Max receipt groups to emit |
| `--min-new <N>` | `1` | Minimum incident hits for `new` |
| `--min-surge <N>` | `3` | Minimum incident hits for `surged` |
| `--surge-ratio <F>` | `3.0` | Minimum incident/baseline rate ratio for `surged` |
| `--min-quiet <N>` | `5` | Minimum baseline hits for `quiet` |
| `--baseline-secs <F>` | auto | Override baseline window length (seconds) |
| `--incident-secs <F>` | auto | Override incident window length (seconds) |
| `--include-stable` | off | Include non-anomalous groups |
| `--compact` | off | Single-line JSON output |

### Check structured claims against receipts

```sh
./bloodtrail check --receipts receipts.json --claims claims.json
```

Expected `claims.json` shape:

```json
{
  "hypotheses": [
    {
      "summary": "payments v2.14.0 exhausted its DB pool causing gateway 502s",
      "confidence": "high",
      "cited_ids": ["N2", "N3"],
      "claimed_metrics": [
        {"id": "N2", "field": "inc_count", "value": "85"},
        {"id": "N3", "field": "service", "value": "payments"}
      ],
      "evidence_against": [],
      "disconfirming_check": "check postgres pg_stat_activity for external locks"
    }
  ],
  "explained_omissions": ["N1"]
}
```

## Throughput and 3-arm benchmark

Measured on Linux `x86_64` (Ryzen 7 5800X3D) across 9 synthetic multi-service incidents (`99,618` total NDJSON lines, ~11k lines per incident, including two raw-field traps hidden from `receipts.json`):

- **Engine throughput:** `99,618` lines in `636.5 ms` (~`156,509` lines/sec), compressing ~2 MB log pairs into `3.5–15.6 KB` of receipts.
- **3-arm agent benchmark (`codex exec`, `reasoning=low`, 27 runs):**

| Arm | Audited Full Pass | Avg Wall Time | Avg Commands | Avg Input Tokens | Avg Output Tokens |
|---|---|---|---|---|---|
| **A: Raw logs + shell only** | 9/9 | 24.6s | 3.6 | 59,724 | 781 |
| **B: Raw logs + `bloodtrail`** | 9/9 | 20.6s (-16%) | 2.6 (-28%) | 49,484 (-17%) | 694 (-11%) |
| **C: `receipts.json` only (no raw)** | 7/9 | 17.2s | 2.4 | 45,730 | 545 |

Key finding: **never hide raw logs behind a summary.** Arm C missed both raw-field traps (`legacy-partner-gw v1.14` and `tax_rate: 0.0825 -> 0.0`), while Arm B used `bloodtrail` as a fast first-pass index and verified the raw JSON lines directly.

Reproduce locally:

```sh
python3 bench/generate_corpus.py
python3 bench/run_bench.py
```

## License

[MIT](LICENSE)
