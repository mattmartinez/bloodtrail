# Changelog

## v0.2.0

### Changes

- Upgrade the Blood toolchain pin to 0.0.22 across CI, release builds, and documentation, and sync `package.blood` to `0.2.0`.
- Add `--format html` to log comparisons and `show --receipts`. Each report includes the interactive viewer, fonts, and receipts in one offline file. The WebAssembly wrapper now finishes writing large reports before it exits.
- Improve template masking and diff accuracy by masking embedded hex IDs, digits, and plain dates, normalizing `key=value` pairs, ignoring line numbers in stack-frame grouping keys, detecting word flips, status flips, latency spikes, and hidden field shifts (`shifted` bucket, `V1`, `V2`, ...), detecting failing-line shared factors (`failing_lines_share`), estimating step-change onset times (`onset_ts`), reporting new pod starts (`pod_started`), gating `first_changed_id` on statistical evidence (`strong_evidence` and `clear_change`), and replacing malformed UTF-8 bytes with U+FFFD instead of rejecting files (`bloodtrail/v0.6`).
- Add `--format digest`, `--receipts-out <FILE>`, `pre_onset_lines`, and `bloodtrail show --receipts <FILE> [ID]` (with native and WebAssembly file-output parity) so agents read a 1 to 3 KB summary instead of full JSON receipts, and update `skills/bloodtrail/SKILL.md`.
- Fix `btfetch` window coverage by making the pre-alert baseline contiguous with the incident window, preserving repeated identical-timestamp lines and page boundaries, stepping back up to three windows when `change_predates_window` is true, and printing `--format digest` by default in a single `bloodtrail` pass.
- Add broad log format coverage in `header.blood` and `parse.blood` across 49 log formats including OTLP multi-record JSON (`resourceLogs`), Traefik, Envoy, Caddy, Docker, FireLens, CloudWatch, GCP, Fluent Bit, Serilog CLEF, MongoDB, zap, pino, structlog, `logfmt`, nginx, Apache, HAProxy, AWS ALB, Express, klog, syslog, log4j, Spring Boot, Python logging, PostgreSQL, MySQL, Redis, CoreDNS, and Heroku router, and emit `DiffStatus.no_timestamps` (exit `3`) when timeless files lack explicit duration overrides.
- Add `bench/quick_gate.py` (wired into CI), `bench/score_real.py`, `bench/README.md`, and `TODO.md`.

## v0.1.3

### Changes

- Refuse false all-clears by adding explicit `summary.status` (`ok`, `no_data`, `unrecognized_format`, and `partial_window`) in `bloodtrail/v0.5`, printing a `STATUS` banner in text and story views, and exiting `3` whenever input coverage is empty, unreadable, or shortened.
- Add `first_changed_id` and `earliest_changed_ids` to `DiffSummary`, and update `skills/bloodtrail/SKILL.md` so agents run `bloodtrail --compact --timeline` silently and answer in under 150 words of plain English without pasting the terminal ASCII card by default.
- Parse AWS CloudTrail JSON fields (`eventTime`, `eventSource`, `eventName`, `errorCode`, `errorMessage`, and `requestID`), preserve multi-line `.NET` detail and exception lines on single entries, and fold multi-entry Loki stack traces back onto their parent record while preferring application `.cs` frames over `System.*` frames.
- Fix template bucket drift in `template.blood` by keying anchors with their token position and removing the silent cluster-zero fallback in `miner_assign`, and add path-aware URL segment merging so letter-only path IDs collapse instead of creating new groups per request.
- Fix `btfetch` LogQL regex escaping for hyphenated and dotted service names under `--ns`, raise default `--max-lines` from `40000` to `200000`, keep post-alert minutes when shortening windows, pass `--partial-window` and `--timeline`, and propagate exit code `3`.

## v0.1.2

### Changes

- Compare the incident against each baseline separately instead of pooling baseline counts. Patterns that agree across every baseline go into `new`, `surged`, or `quiet`; patterns where baselines disagree go into a new `mixed` bucket (`M1`, `M2`, ...) shown in the `BASELINES DISAGREE` footer instead of `CHANGED FIRST` or `LOUDEST`.
- Add per-baseline `base_counts` to JSON receipts (`bloodtrail/v0.4`) and render multi-baseline counts as `50,50->200` with a `base 2x30m00s` header instead of pooled totals.
- Keep `btfetch`'s `yesterday` baseline anchored to its start time when `--max-lines` shortens windows, and note the 30-minute scope in `skills/bloodtrail/SKILL.md`.
- Remove unused parser fields (`is_fallback`, `blank_lines`) and deduplicate unit-suffix token matching found by `bandage`.

## v0.1.1

### Fixes

- Add `from __future__ import annotations` to `btfetch` so it runs on stock macOS `/usr/bin/python3` (Python 3.9).
- Add an agent install prompt section to `README.md`.
- Emit plain-text changelog notes from `CHANGELOG.md` with a `git log` fallback in GitHub Releases.

## v0.1.0

Initial release of `bloodtrail`, an offline baseline and incident log differ and citation checker written in Blood 0.0.20.

### Highlights

- Diffs one or more baseline log files against an incident log file across Loki JSONL, OpenTelemetry JSONL, `journalctl -o json`, and plain text logs.
- Groups records by structured fields first and clusters remaining message text jointly with two-pass Drain so baseline and incident windows share identical templates.
- Emits `--format json` receipts with 12-bin incident time counts, `last_seen_before_end_secs`, service volume deltas, mismatch notes, `omitted_by_top`, and 1-indexed line pointers paired to exact timestamp records.
- Emits `--format story` as a pasteable evidence card with `INCIDENT`, `CHANGED FIRST`, `LOUDEST`, chronological single-lead timeline rows, explicit related IDs, middle-truncated error messages, and `--color auto|always|never` TTY detection.
- Checks structured claim files with `bloodtrail check`, reporting `citations_checked` or `citations_failed` and listing omitted high-ranked anomalies.
- Ships a zero-import WebAssembly build (`bloodtrail.wasm`) with `bin/bloodtrail-wasm` for hosts without a native Blood toolchain such as Intel macOS.
- Includes `skills/bloodtrail/SKILL.md` and `btfetch` for pulling equal-length Loki and Grafana proxy windows with explicit `--baseline-secs` and `--incident-secs`.

### Release tarballs

- `bloodtrail-v0.1.0-linux-x86_64.tar.gz` for x86_64 Linux.
- `bloodtrail-v0.1.0-linux-arm64.tar.gz` for arm64 Linux.
- `bloodtrail-v0.1.0-macos-arm64.tar.gz` for Apple Silicon macOS.
- `bloodtrail-v0.1.0-wasm-portable.tar.gz` for Intel macOS and other hosts with Node.js.
