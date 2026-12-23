# AGENTS.md

`bloodtrail` is a Blood `0.0.20` CLI (std-only, zero external dependencies).

## Dev loop

Ensure Blood is on `PATH` (`export PATH="$HOME/.blood/bin:$PATH"`):

```sh
blood check --all-errors
blood test
blood lint
blood build --release -o ./bloodtrail
```

## Layout

- `parse.blood`: Loki, OTel, journald, and plain-text log parsing + multiline stack joining.
- `template.blood`: Structured-first grouping and two-pass joint Drain template mining.
- `diff.blood`: Multi-baseline rate-normalized diffing, silence caveats, and receipt scoring.
- `check.blood`: Structured JSON claim and visible-omission checker (`citations_checked`).
- `main.blood`: CLI entry point (`bloodtrail` and `bloodtrail check`).
- `bloodtrail_tests.blood`: Unit, `MemFs` CLI, and `std.Tape` property tests.
- `bench/`: 9-incident corpus generator and 3-arm A/B/C evaluation harness.

## Rules

- Keep `bloodtrail` local-first and offline (no unaudited Blood TLS on authenticated endpoints).
- Never label `check` output "verified". The status is `citations_checked` or `citations_failed`.
- Every edit must pass `blood check`, `blood test`, and `blood lint` with 0 findings.
