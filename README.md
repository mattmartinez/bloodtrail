# bloodtrail

Give `bloodtrail` a healthy baseline log file and an incident log file on your machine. It shows what changed with line numbers, prints a short terminal evidence card for a human check, and lists what an AI explanation left out. It runs offline.

`bloodtrail` is written in [Blood](https://github.com/anomalyco/blood) 0.0.20 and uses the standard library only. `main` provides `SystemEnv`, `SystemFs`, and `SystemStdio` with no network capability, so it never calls Blood's unaudited TLS or cryptography packages.

## Two outputs from one set of receipts

`bloodtrail` renders one set of receipts in two ways so the agent and the operator check the same evidence.

- `--format json` prints machine-readable receipts, `summary.status` (`ok`, `no_data`, `unrecognized_format`, or `partial_window`), `first_changed_id` and `earliest_changed_ids`, per-baseline `base_counts`, 12-bin incident time counts, exact `last_seen_before_end_secs` offsets, service volume deltas, mismatch notes, `omitted_by_top` counts, and 1-indexed line pointers for scripts and coding agents.
- `--format story` prints a terminal evidence card with `INCIDENT`, `STATUS` when data is incomplete, `CHANGED FIRST`, `LOUDEST`, at most seven timeline beats with one lead receipt per row and explicit related IDs, the exact time of the last error before log end, `DOESN'T LINE UP`, `BASELINES DISAGREE`, `NOT SHOWN`, and `NOT CHECKED`. The bundled agent skill uses JSON receipts silently and renders this card in chat only when asked.
- `--format text` prints the full receipt table in score order or chronological order with `--timeline`.

## What `bloodtrail` does

Running `bloodtrail` on exported log files produces receipts across `new`, `surged`, `quiet`, and `mixed` buckets.

- It parses Loki JSONL (including JSON strings wrapped in `line` and multi-entry stack traces), structured OpenTelemetry JSONL, AWS CloudTrail JSONL, `journalctl -o json`, and plain text logs. Single-entry and multi-entry stack-trace continuation lines attach to the preceding record.
- It refuses false all-clears. Empty windows (`no_data`), unrecognized JSON payloads (`unrecognized_format`), and shortened or truncated fetches (`partial_window`) emit an explicit `summary.status` and exit `3` instead of exiting `0`.
- It groups records by `service`, `level`, `event`, `error_type`, `status_code`, and top application stack frame first. A two-pass Drain clusterer folds remaining message text and URL path segments jointly across baseline and incident files so both windows map to identical templates.
- It compares the incident against each `--baseline` file separately instead of pooling counts. Patterns that agree across every baseline go into `new`, `surged`, or `quiet`, and patterns where baselines disagree go into `mixed` and appear in the `BASELINES DISAGREE` footer.
- It pairs `first_seen_line` and `last_seen_line` with the exact records that hold `first_seen_ts` and `last_seen_ts`, so newest-first log exports keep accurate line pointers.
- It records quiet groups at the incident timestamp when they were last seen, or marks them absent when they have zero incident hits. It sets `silence_caveat` to `service_zero_logs_check_collector_or_replicas` when a service drops to zero lines across every template.
- It preserves the earliest timestamped anomaly even when `--top` truncates the candidate list, and records the dropped count in `omitted_by_top`.
- It checks structured claim files with `bloodtrail check`. The checker validates receipt IDs and `claimed_metrics`, renders a chronological timeline from receipts, and lists high-ranked anomalies that the claims omit. Status is `citations_checked` or `citations_failed`, never "verified", and prose wording is not checked.

## Build and test

Install [Blood 0.0.20](https://github.com/anomalyco/blood/releases) and Clang 16 or newer, then run these commands.

```sh
export PATH="$HOME/.blood/bin:$PATH"
blood check --all-errors
blood test
blood --json lint | python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if d['count'] == 0 else 1)"
blood build --release -o ./bloodtrail
blood build bloodtrail --release --target wasm32-unknown-unknown --emit cdylib -o ./bloodtrail.wasm
```

Building `bloodtrail.wasm` requires Clang 19 or newer and `wasm-ld` from `lld` (set `BLOOD_CC` and `BLOOD_WASM_LD` if they are not the default `clang` and `wasm-ld`).

### Prebuilt releases and Intel macOS

Tagged [GitHub Releases](https://github.com/mattmartinez/bloodtrail/releases) publish `linux-x86_64`, `linux-arm64`, `macos-arm64`, and `wasm-portable` tarballs with `SHA256SUMS.txt`. Each tarball includes the `bloodtrail` entrypoint, `btfetch`, and `skills/bloodtrail/SKILL.md`.

Hosts without a native Blood toolchain, such as Intel macOS, use the `wasm-portable` tarball with Node.js (no extra WebAssembly runtime required).

```sh
	mkdir -p ~/.local/share/bloodtrail ~/.local/bin ~/.claude/skills
	tar -xzf bloodtrail-v0.1.0-wasm-portable.tar.gz --strip-components=1 -C ~/.local/share/bloodtrail
	ln -sf ~/.local/share/bloodtrail/bloodtrail ~/.local/bin/bloodtrail
	ln -sf ~/.local/share/bloodtrail/skills/bloodtrail/scripts/btfetch ~/.local/bin/btfetch
	ln -sfn ~/.local/share/bloodtrail/skills/bloodtrail ~/.claude/skills/bloodtrail
```

### Install with an agent

Paste this prompt into Claude Code, Antigravity, or Codex to install the latest release for your platform.

```text
Install bloodtrail from the latest GitHub Release of mattmartinez/bloodtrail.

1. Detect my OS and CPU architecture (uname -s and uname -m). Pick the matching release tarball (linux-x86_64, linux-arm64, macos-arm64, or wasm-portable for Intel macOS and other hosts; wasm-portable requires Node.js 18 or newer).
2. Download the tarball and SHA256SUMS.txt into a temp directory and verify the SHA-256 checksum before extracting.
3. Extract into ~/.local/share/bloodtrail (--strip-components=1), make bloodtrail and btfetch executable, and symlink them into ~/.local/bin.
4. Link ~/.local/share/bloodtrail/skills/bloodtrail into any installed agent skills directory (~/.claude/skills, ~/.gemini/config/skills, or ~/.agents/skills).
5. Check whether ~/.local/bin is on PATH and tell me if I should add it to my shell profile.
6. Run a quick smoke test with bloodtrail --help, btfetch --help, and a two-line temp diff with bloodtrail --format story, then clean up the temp files.
7. Check whether BLOODTRAIL_GRAFANA_URL, BLOODTRAIL_LOKI_UID, BLOODTRAIL_GRAFANA_TOKEN, or LOKI_ADDR are set without printing any secret values, and tell me what env vars I still need to export for live Loki fetches.
```

## Diff baseline and incident logs

Print the terminal story card for a human check.

```sh
./bloodtrail \
	--format story \
	--baseline pre_deploy.ndjson \
	--incident outage.ndjson
```

Print JSON receipts for a coding agent or script.

```sh
./bloodtrail \
	--baseline pre_deploy.ndjson \
	--baseline yesterday.ndjson \
	--incident outage.ndjson \
	> receipts.json
```

Store private or work log exports in `local-logs/` or `private-logs/`. [`.gitignore`](.gitignore) excludes both directories and all `*.ndjson`, `*.jsonl`, `receipts*.json`, and `claims*.json` files.

### Agent skill and Loki fetch helper

Link [`skills/bloodtrail`](skills/bloodtrail) into `~/.claude/skills/bloodtrail` or `~/.gemini/config/skills/bloodtrail`. The skill routes noisy service alerts, deploy regressions, and multi-service cascades through [`btfetch`](skills/bloodtrail/scripts/btfetch), while leaving pod crashes, known errors, and latency checks to `kubectl`, Grafana MCP, or metrics.

Set Grafana datasource proxy variables (or `LOKI_ADDR`) to let `btfetch` pull equal-length incident and baseline windows and run `bloodtrail` with explicit `--baseline-secs` and `--incident-secs`.

```sh
	export BLOODTRAIL_GRAFANA_URL="https://grafana.example.com"
	export BLOODTRAIL_LOKI_UID="loki-prod"
	export BLOODTRAIL_GRAFANA_TOKEN="glsa_..."
	export BLOODTRAIL_SERVICE_LABEL="service_name"
	btfetch payments --at 14:05 --ns prod
```

### Diff flags

| Flag | Default | Description |
|---|---|---|
| `-b`, `--baseline <FILE>` | required | Baseline log file. Repeat this flag to compare against multiple baselines. |
| `-i`, `--incident <FILE>` | required | Incident log file. |
| `-f`, `--format <json\|text\|story>` | `json` | Output format. |
| `--color <auto\|always\|never>` | `auto` | Enable ANSI color for `story` and `text` on a terminal. Honors `NO_COLOR`, `FORCE_COLOR`, `CLICOLOR_FORCE`, `CLICOLOR=0`, and `TERM=dumb`. |
| `--timeline` | off | Sort output groups chronologically by event time. |
| `--top <N>` | `40` | Maximum number of receipt groups to output. |
| `--min-new <N>` | `1` | Minimum incident lines required for the `new` bucket. |
| `--min-surge <N>` | `3` | Minimum incident lines required for the `surged` bucket. |
| `--surge-ratio <F>` | `3.0` | Minimum ratio of incident rate to baseline rate for the `surged` bucket. |
| `--min-quiet <N>` | `5` | Minimum baseline lines required for the `quiet` bucket. |
| `--baseline-secs <F>` | auto | Override the baseline window duration in seconds. |
| `--incident-secs <F>` | auto | Override the incident window duration in seconds. |
| `--partial-window` | off | Mark the report `partial_window` and exit `3`. |
| `--include-stable` | off | Include non-anomalous groups in the JSON output. |
| `--compact` | off | Output single-line JSON instead of formatted JSON. |

### Terminal colors

When stdout is a terminal, `--format story` and `--format text` emit ANSI color automatically. Piped output stays plain text unless you pass `--color always`. `--format json` is always plain text.

| Color | Meaning |
|---|---|
| Bold red | `fatal`, `crit`, `critical`, `panic`, `emerg`, and `alert` levels, error counts, and the `LOUDEST` label when errors lead |
| Red | `error` and `severe` messages, and the `last error` footer when errors occurred within 30 seconds of log end |
| Yellow | `warn` messages, quiet and surged changes, `absent` timestamps, caveats, and `DOESN'T LINE UP` mismatches |
| Bold white | Incident file path, service names, the `CHANGED FIRST` summary, and `text` table headers, IDs, and counts |
| White | `info` and `debug` message text such as restart bursts |
| Cyan | Relative offsets, timestamps, the `CHANGED FIRST` label, and `new` buckets and ratios |
| Dim gray | `INCIDENT` metadata, receipt IDs in `story`, `+N related` notes, line numbers, older `last error` footers, `NOT SHOWN`, `NOT CHECKED`, and `stable` rows |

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

The command exits `0` when status is `citations_checked` and exits `1` when status is `citations_failed`. The checker validates receipt IDs, claimed metrics, and unmentioned high-ranked anomalies. It does not judge whether free-text prose is true.

## How `bloodtrail` compares to other tools

Baseline log diffing is not new. `bloodtrail` combines shared templates across both files, per-minute rate changes, raw line receipts, and an omission check on AI claims in one offline binary.

| Tool | What it does well | Where it differs |
|---|---|---|
| [LogJuicer](https://github.com/logjuicer/logjuicer) | Local baseline diff with JSON and HTML reports | Finds unusual lines by similarity without rate-change surges or a claim omission check |
| [gool](https://pypi.org/project/gool/) | Local Drain3 clustering with `--baseline` | Clusters each file separately, which can report the same template as both missing and added, and does not detect surges |
| [CloudWatch compare](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/CWL_AnalyzeLogData_Compare.html) | Compares log patterns against an earlier period | Hosted in AWS only and requires equal-length periods |
| [Sumo LogCompare](https://www.sumologic.com/help/docs/search/behavior-insights/logcompare/) | Ranks new, gone, and changed signatures | Hosted only |
| [Loki Patterns and Logs Drilldown](https://grafana.com/docs/grafana/v13.4/visualizations/simplified-exploration/logs/patterns.md) | Live pattern counts inside Grafana | Covers the last three hours with no baseline diff |
| [lnav](https://github.com/tstack/lnav) | Interactive local log timeline and SQL queries | Does not compute an automated baseline diff |
| [HolmesGPT](https://github.com/HolmesGPT/holmesgpt) and [OpenSRE](https://github.com/Tracer-Cloud/opensre) | Live multi-source investigation agents | Agents that can call `bloodtrail` rather than offline diff tools |

If your logs already live in CloudWatch or Sumo Logic, start with their built-in compare views.

## Why Blood

I wrote `bloodtrail` in Blood because I wanted to build a real tool in Blood. Go and Rust are safer choices for a tool other teams depend on.

Blood gave me a small native binary, derived JSON codecs, capability-checked I/O, and built-in `MemFs` and property tests. The tradeoff is a pre-alpha language with breaking changes, known ownership-checker gaps, and a small contributor pool. Running strictly offline on local files keeps that risk small.

## Test with public Kubernetes logs

Run [`bench/fetch_public_cncf.py`](bench/fetch_public_cncf.py) to download public Kubernetes microservice logs from [RCAEval](https://github.com/phamquiluan/RCAEval) into the git-ignored `bench/public/` directory.

```sh
python3 bench/fetch_public_cncf.py --dataset re3-ob --run
```

Pass `--dataset multi-source` for the 12 MB archive with 171,322 Online Boutique lines, or pass `--dataset re3-ob` for the 182 MB archive with 30 Online Boutique code-fault runs at about 70,000 lines per run. On Linux `x86_64` on a Ryzen 7 5800X3D, `bloodtrail` processed 10 distinct `RE3-OB` runs totaling 695,283 lines in 5.4 seconds, at about 128,700 lines per second.

## Synthetic benchmark notes

The repository includes 9 synthetic incidents totaling 99,618 lines under `bench/`. Two incidents hide decisive fields outside the summary, placing `client_version` past the excerpt cutoff and `tax_rate` inside stable HTTP 200 logs.

Regenerate the synthetic corpus and rerun the 27 benchmark trials in `codex exec` with low reasoning using these commands.

```sh
python3 bench/generate_corpus.py
python3 bench/run_bench.py
```

In a single-replicate run per case on those synthetic logs, Arm A with raw shell tools and Arm B with raw logs plus `bloodtrail` both passed 9 of 9 incidents. Arm C with `receipts.json` alone passed 7 of 9 and missed both raw-field traps. Arm B averaged 20.6 s and 2.6 commands against 24.6 s and 3.6 commands for Arm A. Treat that run as a sanity check showing that `bloodtrail` must sit beside raw logs rather than replace them.

## License

`bloodtrail` is licensed under the [MIT License](LICENSE).
