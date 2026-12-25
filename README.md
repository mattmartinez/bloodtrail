# bloodtrail

During an outage, logs flood with cascading errors, and the loudest failure usually belongs to a downstream victim. `bloodtrail` compares a healthy baseline window against an incident window offline and surfaces what changed first, with exact line numbers.

![Sample incident showing a payments pool error two minutes and four seconds before gateway errors](docs/trail.png)

Use `--format html` for an interactive offline report or try [the sample](docs/trail.html) from a local checkout. Select a point or use the arrow keys to inspect its log lines. The trail shows event order. Time labels show the gaps.

## Why it belongs in a stack

- **Separates onset from cascade.** Builds one shared pattern set across baseline and incident logs, estimates step-change onset times, flags new pod restarts, and lists one-off lines from the minute before the first change.
- **Catches quiet regressions.** Detects patterns that went silent, wording flips such as "order placed" turning into "order failed", HTTP status shifts, latency jumps, and hidden JSON field splits where errors hit only one zone, tier, or version.
- **Fits agent and operator workflows.** `--format digest` turns tens of kilobytes of logs into a 1 to 3 KB summary backed by full JSON receipts on disk, `bloodtrail show` inspects any item in full, and `--format story` renders a short terminal timeline card.
- **Refuses false all-clears.** Exits `3` when inputs are empty, shortened, unreadable, or missing timestamps, and reports `no clear change` when nothing crosses the statistical evidence bar.
- **Drops in with no backend or license.** One offline binary reads 49 common log formats across Kubernetes, Loki, OpenTelemetry OTLP JSON, CloudTrail, `journalctl`, reverse proxies, databases, and application loggers. Invalid UTF-8 bytes are replaced with U+FFFD instead of rejecting the file.

### Operational boundaries

`bloodtrail` only sees what services log. Silent resource saturation and network faults that leave no log trace still belong to metrics, traces, and `kubectl`. Every output is evidence with line pointers, never "root cause" or "verified".

## Measured performance

Verified on this build against 150 public [RCAEval](https://zenodo.org/records/14590730) microservice incidents and the 49-format offline gate.

| Check | Result | Notes |
|---|---|---|
| 90 rollout incidents (`OB`, `SS`, `TT`) | 90 of 90 faulty service first | 60 of 90 first and 86 of 90 top three with pod names removed |
| 60 no-rollout incidents (`OB2`, `SS2`) | 8 of 60 first, 15 of 60 top three | Logs stay silent on most non-rollout faults |
| 90 healthy windows | 49 of 90 `no clear change` | 41 of 90 still claim a change on bursty traffic |
| 49 log formats (`bench/quick_gate.py`) | 49 of 49 failures found | 47 timestamps, 49 levels, 0 refused, 0 noise |
| `--format digest` size (30 sampled rollouts) | 1.4 to 3.0 KB median (3.3 KB max) | Faulty service named in 30 of 30 runs |

Rollout accuracy mainly reflects spotting which service restarted or rolled out first. It narrows the search space rather than explaining the bug. See [TODO.md](TODO.md) for the roadmap, starting with metrics alongside logs, single-file `scan`, and full-day streaming.

## Usage

Write one self-contained HTML file from logs or saved receipts. Open it in a browser. It contains log excerpts and file paths, so treat it like the original logs.

```sh
	./bloodtrail --format html -b pre_deploy.ndjson -i outage.ndjson > incident.html
	./bloodtrail show --receipts receipts.json -f html > saved.html
```

Print a short digest for a coding agent while writing full JSON receipts in one pass, then inspect individual receipt IDs on demand.

```sh
	./bloodtrail -f digest --receipts-out receipts.json -b pre_deploy.ndjson -i outage.ndjson
	./bloodtrail show --receipts receipts.json N1
```

Print a terminal evidence card for a human check, or pass multiple `--baseline` files to separate agreed changes from baseline disagreements (`mixed`).

```sh
	./bloodtrail -f story -b pre_deploy.ndjson -b yesterday.ndjson -i outage.ndjson
```

Run `./bloodtrail --help` for all flags, thresholds, and output formats.

### Live Loki alerts and agent skill

Link [`skills/bloodtrail`](skills/bloodtrail) into `~/.claude/skills/bloodtrail` or `~/.gemini/config/skills/bloodtrail`. Export Grafana datasource proxy variables (or `LOKI_ADDR`) so [`btfetch`](skills/bloodtrail/scripts/btfetch) pulls contiguous equal-length windows, preserves identical-timestamp lines and page boundaries, steps back automatically when a change predates the window, writes `receipts.json`, and prints the short digest.

```sh
	export BLOODTRAIL_GRAFANA_URL="https://grafana.example.com"
	export BLOODTRAIL_LOKI_UID="loki-prod"
	export BLOODTRAIL_GRAFANA_TOKEN="glsa_..."
	export BLOODTRAIL_SERVICE_LABEL="service_name"
	btfetch payments --at 14:05 --ns prod
```

Run `btfetch --help` for window and namespace options. Store private log exports in `local-logs/` or `private-logs/`, which are git-ignored.

### Check structured claims against receipts

Run `bloodtrail check` to validate cited receipt IDs, claimed counts or fields, and unmentioned high-ranked anomalies.

```sh
	./bloodtrail check --receipts receipts.json --claims claims.json
```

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

The command exits `0` for `citations_checked` and `1` for `citations_failed`. It checks citations and metrics only, never prose truthfulness.

## Install and build

Tagged [GitHub Releases](https://github.com/mattmartinez/bloodtrail/releases) publish `linux-x86_64`, `linux-arm64`, `macos-arm64`, and `wasm-portable` tarballs with `SHA256SUMS.txt`. Each tarball includes `bloodtrail`, `btfetch`, and `skills/bloodtrail/SKILL.md`. Hosts without a native binary, such as Intel macOS, use `wasm-portable` with Node.js 18 or newer.

```sh
	mkdir -p ~/.local/share/bloodtrail ~/.local/bin ~/.claude/skills
	tar -xzf bloodtrail-<TAG>-wasm-portable.tar.gz --strip-components=1 -C ~/.local/share/bloodtrail
	ln -sf ~/.local/share/bloodtrail/bloodtrail ~/.local/bin/bloodtrail
	ln -sf ~/.local/share/bloodtrail/skills/bloodtrail/scripts/btfetch ~/.local/bin/btfetch
	ln -sfn ~/.local/share/bloodtrail/skills/bloodtrail ~/.claude/skills/bloodtrail
```

### Install with an agent

Paste this prompt into Claude Code, Antigravity, or Codex to install the latest release.

```text
Install bloodtrail from the latest GitHub Release of mattmartinez/bloodtrail.

1. Detect my OS and CPU architecture (uname -s and uname -m). Pick the matching release tarball (linux-x86_64, linux-arm64, macos-arm64, or wasm-portable for Intel macOS and other hosts; wasm-portable requires Node.js 18 or newer).
2. Download the tarball and SHA256SUMS.txt into a temp directory and verify the SHA-256 checksum before extracting.
3. Extract into ~/.local/share/bloodtrail (--strip-components=1), make bloodtrail and btfetch executable, and symlink them into ~/.local/bin.
4. Link ~/.local/share/bloodtrail/skills/bloodtrail into any installed agent skills directory (~/.claude/skills, ~/.gemini/config/skills, or ~/.agents/skills).
5. Check whether ~/.local/bin is on PATH and tell me if I should add it to my shell profile.
6. Run a quick smoke test with bloodtrail --help, btfetch --help, and a two-line temp diff with bloodtrail --format digest, then clean up the temp files.
7. Check whether BLOODTRAIL_GRAFANA_URL, BLOODTRAIL_LOKI_UID, BLOODTRAIL_GRAFANA_TOKEN, or LOKI_ADDR are set without printing any secret values, and tell me what env vars I still need to export for live Loki fetches.
```

### Build and verify from source

Install [Blood 0.0.22](https://github.com/anomalyco/blood/releases) and Clang 16 or newer (Clang 19 and `wasm-ld` for WebAssembly).

```sh
	export PATH="$HOME/.blood/bin:$PATH"
	tools/check.sh
	blood build --release -o ./bloodtrail
	python3 -m unittest skills/bloodtrail/scripts/test_btfetch.py
	python3 bench/quick_gate.py --bin ./bloodtrail --btfetch skills/bloodtrail/scripts/btfetch
```

`tools/check.sh` runs type checking, unit and property tests, `blood lint`, and Bandage. `bench/quick_gate.py` verifies word flips, blind spots, 49 log formats, `btfetch` step-back, and digest output in under 10 seconds with no downloads. See [bench/README.md](bench/README.md) for full 150-incident RCAEval scoring and [CONTRIBUTING.md](CONTRIBUTING.md) for code standards.

## How it compares

| Tool | What it does well | Where it differs |
|---|---|---|
| [LogJuicer](https://github.com/logjuicer/logjuicer) | Local baseline diff with JSON and HTML reports | Finds unusual lines by similarity without rate surges, value shifts, or claim checks |
| [gool](https://pypi.org/project/gool/) | Local Drain3 clustering with `--baseline` | Clusters each file separately and does not detect surges or value shifts |
| [CloudWatch compare](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/CWL_AnalyzeLogData_Compare.html) | Compares log patterns against an earlier period | Hosted in AWS only and requires equal-length periods |
| [Sumo LogCompare](https://www.sumologic.com/help/docs/search/behavior-insights/logcompare/) | Ranks new, gone, and changed signatures | Hosted only |
| [Loki Patterns and Logs Drilldown](https://grafana.com/docs/grafana/v13.4/visualizations/simplified-exploration/logs/patterns.md) | Live pattern counts inside Grafana | Covers the last three hours with no baseline diff |
| [lnav](https://github.com/tstack/lnav) | Interactive local log timeline and SQL queries | Does not compute an automated baseline diff |
| [HolmesGPT](https://github.com/HolmesGPT/holmesgpt) and [OpenSRE](https://github.com/Tracer-Cloud/opensre) | Live multi-source investigation agents | Agents that can call `bloodtrail` rather than offline diff tools |

If your logs already live in CloudWatch or Sumo Logic, start with their built-in compare views.

## Why Blood

`bloodtrail` is written in Blood 0.0.22 using only the standard library. `main` provides `SystemEnv`, `SystemFs`, and `SystemStdio` with no network capability, so the binary stays strictly offline and never touches Blood's unaudited TLS or cryptography packages.

Blood gave this project a small native binary, derived JSON codecs, capability-checked I/O, and built-in `MemFs` and property tests. Go and Rust are safer choices for a tool other teams depend on because Blood is pre-alpha with breaking changes and a small contributor pool. Keeping the binary strictly offline on local files contains that risk.

## License

`bloodtrail` is licensed under the [MIT License](LICENSE).
