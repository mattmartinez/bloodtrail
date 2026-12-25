#!/usr/bin/env python3
"""Score a bloodtrail binary against converted RCAEval incident runs.

Expects --data-dir containing runs/<DATASET>/<case>/{base.ndjson,inc.ndjson,aa1.ndjson,aa2.ndjson,truth.json}.
Run this before a release to catch regressions in first-changed accuracy, healthy false-alarm rate,
no-pod accuracy, and digest size.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

CHANGED_BUCKETS = ("new", "surged", "quiet", "shifted")
POD_FIELD_RE = re.compile(rb'"pod": "[^"]*", ')


def run_json(bin_path: str, args: list[str]) -> dict:
    proc = subprocess.run([bin_path, "--compact", *args], capture_output=True, text=True)
    if proc.returncode not in (0, 3):
        raise RuntimeError(f"{bin_path} exited {proc.returncode}: {proc.stderr[:300]}")
    return json.loads(proc.stdout)


def score_run(bin_path: str, case_dir: str) -> dict:
    truth = json.load(open(os.path.join(case_dir, "truth.json"), encoding="utf-8"))["truth"]
    t0 = time.monotonic()
    rep = run_json(bin_path, ["--top", "100000", "-b", os.path.join(case_dir, "base.ndjson"), "-i", os.path.join(case_dir, "inc.ndjson")])
    sec = time.monotonic() - t0
    aa = run_json(bin_path, ["--top", "100000", "-b", os.path.join(case_dir, "aa1.ndjson"), "-i", os.path.join(case_dir, "aa2.ndjson")])

    groups = [g for g in rep["groups"] if g["bucket"] in CHANGED_BUCKETS]
    by_id = {g["id"]: g for g in groups}
    first = by_id.get(rep["summary"]["first_changed_id"])
    top3: list[str] = []
    for gid in rep["summary"].get("earliest_changed_ids", []):
        svc = by_id.get(gid, {}).get("service")
        if svc and svc not in top3:
            top3.append(svc)
    return {
        "run": os.path.basename(case_dir),
        "truth": truth,
        "first_ok": bool(first) and first["service"] == truth,
        "top3_ok": truth in top3[:3],
        "groups": len(groups),
        "aa_all": sum(g["bucket"] in CHANGED_BUCKETS for g in aa["groups"]),
        "aa_clear": bool(aa["summary"].get("clear_change")),
        "aa_strong": sum(1 for g in aa["groups"] if g.get("strong_evidence")),
        "sec": sec,
    }


def score_nopod_run(bin_path: str, case_dir: str) -> tuple[bool, bool]:
    truth = json.load(open(os.path.join(case_dir, "truth.json"), encoding="utf-8"))["truth"]
    with tempfile.TemporaryDirectory(prefix="bt_nopod_") as td:
        for name in ("base", "inc"):
            raw = open(os.path.join(case_dir, f"{name}.ndjson"), "rb").read()
            open(os.path.join(td, name), "wb").write(POD_FIELD_RE.sub(b"", raw))
        rep = run_json(bin_path, ["--top", "100000", "-b", os.path.join(td, "base"), "-i", os.path.join(td, "inc")])
    by_id = {g["id"]: g for g in rep["groups"]}
    first = by_id.get(rep["summary"]["first_changed_id"])
    top3: list[str] = []
    for gid in rep["summary"].get("earliest_changed_ids", []):
        svc = by_id.get(gid, {}).get("service")
        if svc and svc not in top3:
            top3.append(svc)
    return bool(first) and first["service"] == truth, truth in top3[:3]


def score_digest_run(bin_path: str, case_dir: str) -> tuple[int, bool, int, bool]:
    truth = json.load(open(os.path.join(case_dir, "truth.json"), encoding="utf-8"))["truth"]
    proc = subprocess.run(
        [bin_path, "-f", "digest", "-b", os.path.join(case_dir, "base.ndjson"), "-i", os.path.join(case_dir, "inc.ndjson")],
        capture_output=True, text=True,
    )
    if proc.returncode not in (0, 3):
        raise RuntimeError(proc.stderr[:300])
    out = proc.stdout
    return len(out.encode("utf-8")), truth in out, out.count("\n"), "one-off lines" in out


def main() -> int:
    ap = argparse.ArgumentParser(description="Score bloodtrail on real RCAEval incidents")
    ap.add_argument("bin_path", help="Path to bloodtrail binary")
    ap.add_argument("--data-dir", required=True, help="Directory containing runs/<DATASET>/*")
    ap.add_argument("--datasets", nargs="+", default=["OB", "SS", "TT", "OB2", "SS2"], help="Datasets to score")
    ap.add_argument("--nopod", action="store_true", help="Also score rollout datasets with pod names removed")
    ap.add_argument("--digest", action="store_true", help="Also check --format digest size and recall")
    ap.add_argument("--workers", type=int, default=4, help="Parallel worker count (default: 4)")
    ap.add_argument("--out-json", default="", help="Optional path to write per-run JSON summary")
    args = ap.parse_args()

    summary: dict[str, object] = {}
    for ds in args.datasets:
        dirs = sorted(d.rstrip("/") for d in glob.glob(os.path.join(args.data_dir, "runs", ds, "*/")))
        if not dirs:
            print(f"{ds:4s} no runs found under {args.data_dir}/runs/{ds}", flush=True)
            continue
        with ThreadPoolExecutor(args.workers) as ex:
            rows = list(ex.map(lambda d: score_run(args.bin_path, d), dirs))
        n = len(rows)
        med = lambda k: sorted(r[k] for r in rows)[n // 2]
        first = sum(r["first_ok"] for r in rows)
        top3 = sum(r["top3_ok"] for r in rows)
        hc = sum(r["aa_clear"] for r in rows)
        print(
            f"{ds:4s} first={first:2d}/{n} top3={top3:2d}/{n} "
            f"healthy_clear={hc:2d}/{n} (med_all={med('aa_all'):3d}, med_strong={med('aa_strong'):2d}) "
            f"groups_med={med('groups'):3d} sec_med={med('sec'):.2f}",
            flush=True,
        )
        summary[ds] = rows

    if args.nopod:
        for ds in [d for d in args.datasets if d in ("OB", "SS", "TT")]:
            dirs = sorted(d.rstrip("/") for d in glob.glob(os.path.join(args.data_dir, "runs", ds, "*/")))
            if not dirs:
                continue
            with ThreadPoolExecutor(args.workers) as ex:
                rows = list(ex.map(lambda d: score_nopod_run(args.bin_path, d), dirs))
            n = len(rows)
            print(f"nopod {ds:3s} first={sum(r[0] for r in rows):2d}/{n} top3={sum(r[1] for r in rows):2d}/{n}", flush=True)

    if args.digest:
        for ds in args.datasets:
            dirs = sorted(d.rstrip("/") for d in glob.glob(os.path.join(args.data_dir, "runs", ds, "*/")))[::3]
            if not dirs:
                continue
            with ThreadPoolExecutor(args.workers) as ex:
                rows = list(ex.map(lambda d: score_digest_run(args.bin_path, d), dirs))
            n = len(rows)
            sizes = sorted(r[0] for r in rows)
            lines = sorted(r[2] for r in rows)
            print(
                f"digest {ds:3s} med={sizes[n // 2] / 1024:.1f}KB max={sizes[-1] / 1024:.1f}KB "
                f"lines_med={lines[n // 2]} truth_named={sum(r[1] for r in rows)}/{n} pre_onset={sum(r[3] for r in rows)}/{n}",
                flush=True,
            )

    if args.out_json:
        with open(args.out_json, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
