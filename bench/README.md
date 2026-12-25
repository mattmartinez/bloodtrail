# Benchmarks and regression gates

This directory holds the offline regression gate, the real-incident scoring script, the public dataset fetcher, and the synthetic agent benchmark.

## Offline regression gate

Run `bench/quick_gate.py` after building `./bloodtrail`. It needs no downloads and finishes in under 10 seconds. CI runs it on every push and pull request.

	python3 bench/quick_gate.py --bin ./bloodtrail --btfetch skills/bloodtrail/scripts/btfetch

The gate checks five areas and exits nonzero on any regression.

- Word flips across 8 JSON and Java log cases such as "order placed" turning into "order failed".
- Blind spots including latency spikes, hidden field shifts, deploy line-number moves, unequal window lengths, `logfmt` levels inside Loki lines, invalid UTF-8 bytes, midnight date rollovers, failing-lines shared factors, and step-change onset ordering.
- Format coverage across 49 log formats, verifying failure detection, timestamp parsing, level extraction, zero noise, zero `unrecognized_format` refusals, and `no_timestamps` status on timeless formats.
- `btfetch` contiguous windows, identical-timestamp line preservation, and automatic step-back across 4 mock Loki onset offsets.
- `--format digest` output size, `no clear change` reporting on healthy logs, and `bloodtrail show --receipts`.

## Real incident scoring

Run `bench/score_real.py` before a release against converted [RCAEval](https://zenodo.org/records/14590730) runs (`OB`, `SS`, `TT`, `OB2`, and `SS2`).

	python3 bench/score_real.py ./bloodtrail --data-dir /path/to/eval --nopod --digest

Each dataset directory under `--data-dir` expects `runs/<DATASET>/<case>/` containing `base.ndjson`, `inc.ndjson`, `aa1.ndjson`, `aa2.ndjson`, and `truth.json`. The script reports first-changed accuracy, top-three accuracy, healthy-window false-alarm counts, no-pod accuracy, and digest size.

## Public dataset download

Run `bench/fetch_public_cncf.py` to download public Kubernetes microservice logs from RCAEval into git-ignored `bench/public/`.

	python3 bench/fetch_public_cncf.py --dataset re3-ob --run

## Synthetic agent benchmark

Run `bench/generate_corpus.py` and `bench/run_bench.py` to generate the 9 synthetic incidents and compare raw shell tools against `bloodtrail`.

	python3 bench/generate_corpus.py
	python3 bench/run_bench.py
