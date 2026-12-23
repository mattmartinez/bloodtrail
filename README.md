# bloodtrail

`bloodtrail` compares healthy baseline log files against an incident log file on your machine. It folds log lines into templates across all input windows, reports groups that are new, surged, or quiet with exact line numbers, and checks structured incident claims against those receipts.

`bloodtrail` is written in [Blood](https://github.com/anomalyco/blood) 0.0.20 and uses the standard library only. It reads local files and makes no network calls, so it never touches Blood's unaudited TLS or cryptography packages.

## What `bloodtrail` does

Running `bloodtrail` on exported log files produces a JSON receipt report.

- It parses Loki JSONL, including JSON strings wrapped in `line`, structured OpenTelemetry JSONL, `journalctl -o json`, and plain text logs. Stack-trace continuation lines attach to the preceding record.
- It groups records by `service`, `level`, `event`, `error_type`, `status_code`, and top application stack frame first. A two-pass Drain clusterer then folds remaining message text jointly across baseline and incident files so both windows map to identical templates.
- It compares rates per minute across one or more `--baseline` files and records baseline agreement in `baseline_agreement`.
- It sets `silence_caveat` to `service_zero_logs_check_collector_or_replicas` when a service drops to zero lines across every template. That flag separates collector drops and scale-downs from application stalls.
- It records 1-indexed line numbers, timestamps, pods, trace IDs, and raw excerpts in each receipt, such as `N1`, `S1`, and `Q1`. You can jump from any receipt straight to the raw line with `jq` or `rg`.
- It validates structured claim files with `bloodtrail check`. The checker verifies receipt IDs and claimed values, renders a chronological timeline from receipts, and lists high-ranked anomalies that the claims omit. Status is `citations_checked` or `citations_failed`, never "verified", because accurate citations do not prove root cause.

## Build and test

Install [Blood 0.0.20](https://github.com/anomalyco/blood/releases) and Clang 16 or newer, then run these commands.

```sh
export PATH="$HOME/.blood/bin:$PATH"
blood check --all-errors
blood test
blood lint
blood build --release -o ./bloodtrail
```

The release build produces a single Linux `x86_64` binary of 667 KB with no external runtime dependencies.

## Diff baseline and incident logs

Pass at least one baseline file and one incident file to print receipts to stdout.

```sh
./bloodtrail \
	--baseline pre_deploy.ndjson \
	--baseline yesterday.ndjson \
	--incident outage.ndjson \
	> receipts.json
```

Store private or work log exports in `local-logs/` or `private-logs/`. [`.gitignore`](.gitignore) excludes both directories and all `*.ndjson`, `*.jsonl`, `receipts*.json`, and `claims*.json` files.

### Diff flags

| Flag | Default | Description |
|---|---|---|
| `-b`, `--baseline <FILE>` | required | Baseline log file. Repeat this flag to compare against multiple baselines. |
| `-i`, `--incident <FILE>` | required | Incident log file. |
| `--top <N>` | `40` | Maximum number of receipt groups to output. |
| `--min-new <N>` | `1` | Minimum incident lines required for the `new` bucket. |
| `--min-surge <N>` | `3` | Minimum incident lines required for the `surged` bucket. |
| `--surge-ratio <F>` | `3.0` | Minimum ratio of incident rate to baseline rate for the `surged` bucket. |
| `--min-quiet <N>` | `5` | Minimum baseline lines required for the `quiet` bucket. |
| `--baseline-secs <F>` | auto | Override the baseline window duration in seconds. |
| `--incident-secs <F>` | auto | Override the incident window duration in seconds. |
| `--include-stable` | off | Include non-anomalous groups in the JSON output. |
| `-f`, `--format <json\|text>` | `json` | Output format. Use `json` for scripts and agents, or `text` for terminal tables. |
| `--timeline` | off | Sort output groups chronologically by first-seen timestamp. |
| `--compact` | off | Output single-line JSON instead of formatted JSON. |

## Check structured claims against receipts

Run `bloodtrail check` to validate a claim file against a receipt report.

```sh
./bloodtrail check --receipts receipts.json --claims claims.json
```

Write `claims.json` in this format.

```json
{
	"hypotheses": [
		{
			"summary": "payments v2.14.0 exhausted its database pool and caused gateway 502 errors",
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

The command exits `0` when status is `citations_checked` and exits `1` when status is `citations_failed`.

## Test with public Kubernetes logs

Run [`bench/fetch_public_cncf.py`](bench/fetch_public_cncf.py) to download public Kubernetes microservice logs from [RCAEval](https://github.com/phamquiluan/RCAEval) into the git-ignored `bench/public/` directory.

```sh
python3 bench/fetch_public_cncf.py --dataset re3-ob --run
```

Pass `--dataset multi-source` for the 12 MB archive with 171,322 Online Boutique lines, or pass `--dataset re3-ob` for the 182 MB archive with 30 Online Boutique code-fault runs at about 70,000 lines per run. On Linux `x86_64` on a Ryzen 7 5800X3D, `bloodtrail` processed 10 distinct `RE3-OB` runs totaling 695,283 lines in 5.4 seconds, at about 128,700 lines per second.

## Three-arm agent benchmark

We tested whether `bloodtrail` helps a coding agent investigate logs across 9 synthetic multi-service incidents totaling 99,618 lines. Two incidents hid decisive fields outside the `bloodtrail` summary, placing `client_version` past the excerpt cutoff and `tax_rate` inside stable HTTP 200 logs.

Regenerate the synthetic corpus and rerun the 27 benchmark trials in `codex exec` with low reasoning using these commands.

```sh
python3 bench/generate_corpus.py
python3 bench/run_bench.py
```

`bloodtrail` processed all 99,618 synthetic lines in 636.5 ms, at about 156,500 lines per second, and compressed each 2 MB log pair into 3.5 KB to 15.6 KB of JSON receipts.

| Arm | Inputs | Audited full pass | Average wall time | Average commands | Average input tokens | Average output tokens |
|---|---|---|---|---|---|---|
| Arm A | Raw logs and shell tools only | 9 of 9 | 24.6 s | 3.6 | 59,724 | 781 |
| Arm B | Raw logs and `bloodtrail` | 9 of 9 | 20.6 s | 2.6 | 49,484 | 694 |
| Arm C | `receipts.json` only, without raw files | 7 of 9 | 17.2 s | 2.4 | 45,730 | 545 |

Arm C failed both raw-field traps because it could not inspect the full lines. Arm B matched Arm A on accuracy while cutting average wall time by 16 percent, shell commands by 28 percent, and input tokens by 17 percent. Use `bloodtrail` as a fast index beside raw logs rather than as a replacement for raw logs.

## License

`bloodtrail` is licensed under the [MIT License](LICENSE).
