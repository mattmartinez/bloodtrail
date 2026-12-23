# AGENTS.md

`bloodtrail` is a Blood 0.0.20 command-line tool that depends only on the Blood standard library.

## Build and verify

Put Blood on `PATH` and run all four checks after any edit.

```sh
export PATH="$HOME/.blood/bin:$PATH"
blood check --all-errors
blood test
blood lint
blood build --release -o ./bloodtrail
```

## Source layout

All Blood modules live at the package root, and all benchmark scripts live under `bench/`.

- `parse.blood` parses Loki JSONL, structured OpenTelemetry JSONL, journald JSON, and plain text logs, and attaches stack-trace continuation lines.
- `template.blood` groups records by structured fields first and runs two-pass joint Drain template mining on remaining message text.
- `diff.blood` computes multi-baseline per-minute rate diffs, silence caveats, and receipt scores.
- `check.blood` validates structured claim files against receipts and reports unmentioned high-ranked anomalies.
- `main.blood` implements the `bloodtrail` and `bloodtrail check` command-line interface.
- `bloodtrail_tests.blood` holds unit tests, `MemFs` command-line tests, and `std.Tape` property tests.
- `bench/generate_corpus.py` generates the 9 synthetic incidents used in the three-arm benchmark.
- `bench/run_bench.py` runs the 27-trial A, B, and C agent benchmark.
- `bench/fetch_public_cncf.py` downloads and converts public RCAEval Online Boutique Kubernetes logs into `bench/public/`.

## Rules

Follow these constraints when you change the repository.

- Keep `bloodtrail` offline and local-only. Do not add calls that use Blood's unaudited TLS or cryptography packages.
- Keep `bloodtrail check` statuses named `citations_checked` and `citations_failed`. Never label output as verified.
- Keep `local-logs/`, `private-logs/`, `bench/public/`, `bench/corpus/`, and `*.ndjson` untracked in Git.
- Verify that `blood check --all-errors`, `blood test`, and `blood lint` exit 0 with zero findings before you commit.
