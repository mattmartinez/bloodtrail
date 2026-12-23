#!/usr/bin/env python3
"""Fetch and convert public CNCF / Kubernetes microservice incident logs (RCAEval Online Boutique).

Downloads into git-ignored `bench/public/` so real Kubernetes logs stay outside Git
while remaining 100% reproducible from public Zenodo/GitHub artifacts.

Sources:
  - multi-source (~12 MB, 171k Online Boutique K8s lines):
      https://github.com/phamquiluan/RCAEval/releases/download/0.2.0/multi-source-data.zip
  - re3-ob (~182 MB, 30 Online Boutique K8s code-fault cases, ~70k lines/case):
      https://zenodo.org/records/14590730/files/RE3-OB.zip?download=1
"""

import argparse
import csv
import glob
import json
import os
import subprocess
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUB_DIR = os.path.join(ROOT, "bench", "public")

DATASETS = {
    "multi-source": (
        "https://github.com/phamquiluan/RCAEval/releases/download/0.2.0/multi-source-data.zip",
        "multi-source-data.zip",
        "multi-source",
    ),
    "re3-ob": (
        "https://zenodo.org/records/14590730/files/RE3-OB.zip?download=1",
        "RE3-OB.zip",
        "RE3-OB",
    ),
}


def download_and_extract(key: str) -> str:
    url, archive_name, out_sub = DATASETS[key]
    os.makedirs(PUB_DIR, exist_ok=True)
    archive_path = os.path.join(PUB_DIR, archive_name)
    extract_dir = os.path.join(PUB_DIR, out_sub)

    if not os.path.exists(archive_path):
        print(f"Downloading {key} from {url} ...")
        urllib.request.urlretrieve(url, archive_path)
    if not os.path.exists(extract_dir):
        print(f"Extracting {archive_path} -> {extract_dir} ...")
        with zipfile.ZipFile(archive_path, "r") as zf:
            zf.extractall(extract_dir)
    return extract_dir


def convert_case(case_dir: str) -> tuple[int, int]:
    inject_file = os.path.join(case_dir, "inject_time.txt")
    logs_file = os.path.join(case_dir, "logs.csv")
    inject_s = int(open(inject_file).read().strip())
    inject_ns = inject_s * 1_000_000_000

    base_p = os.path.join(case_dir, "base.ndjson")
    inc_p = os.path.join(case_dir, "inc.ndjson")
    nb = ni = 0
    with open(logs_file, newline="") as f, open(base_p, "w") as fb, open(inc_p, "w") as fi:
        reader = csv.DictReader(f)
        for row in reader:
            ts_raw = (row.get("timestamp") or "").strip()
            try:
                ts_ns = int(ts_raw)
            except ValueError:
                continue
            if ts_ns < 10**12:
                ts_ns *= 1_000_000_000
            elif ts_ns < 10**15:
                ts_ns *= 1_000_000
            rec = {
                "ts": str(ts_ns),
                "service": row.get("container_name") or row.get("service") or "unknown",
                "level": row.get("level") or "",
                "event": row.get("req_path") or "",
                "error_type": row.get("error") or "",
                "msg": row.get("message") or "",
            }
            pod = (row.get("pod_name") or row.get("pod") or "").strip()
            if pod:
                rec["pod"] = pod
            node = (row.get("node_name") or row.get("node") or "").strip()
            if node:
                rec["node"] = node
            line = json.dumps(rec) + "\n"
            if ts_ns < inject_ns:
                fb.write(line)
                nb += 1
            else:
                fi.write(line)
                ni += 1
    return nb, ni


def main():
    ap = argparse.ArgumentParser(description="Fetch and convert public RCAEval Online Boutique K8s logs")
    ap.add_argument("--dataset", choices=["multi-source", "re3-ob"], default="re3-ob")
    ap.add_argument("--run", action="store_true", help="Also run ./bloodtrail on each converted case")
    args = ap.parse_args()

    extract_dir = download_and_extract(args.dataset)
    log_files = sorted(glob.glob(os.path.join(extract_dir, "**", "logs.csv"), recursive=True))
    print(f"Found {len(log_files)} cases with logs.csv under {extract_dir}")

    bin_path = os.path.join(ROOT, "bloodtrail")
    for lf in log_files:
        cdir = os.path.dirname(lf)
        rel = os.path.relpath(cdir, extract_dir)
        nb, ni = convert_case(cdir)
        msg = f"  {rel:28s} | base={nb:6d} inc={ni:6d}"
        if args.run and os.path.exists(bin_path):
            res = subprocess.run(
                [bin_path, "-b", os.path.join(cdir, "base.ndjson"), "-i", os.path.join(cdir, "inc.ndjson")],
                capture_output=True, text=True, check=True,
            )
            rep = json.loads(res.stdout)
            s = rep["summary"]
            top = rep["groups"][0] if rep["groups"] else None
            top_s = f"{top['id']} {top['bucket']} {top['service']} ({top['base_count']}->{top['inc_count']})" if top else "none"
            msg += f" | new={s['new_groups']} surge={s['surged_groups']} quiet={s['quiet_groups']} | top={top_s}"
        print(msg)


if __name__ == "__main__":
    main()
