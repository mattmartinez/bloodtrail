# Changelog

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
