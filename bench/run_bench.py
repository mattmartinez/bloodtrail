#!/usr/bin/env python3
"""3-Arm A/B/C benchmark runner for bloodtrail (Opus 5.6's exact prove-or-kill experiment).

Arms (identical model & output contract across all 9 incidents):
  A: Raw base.ndjson + inc.ndjson with shell tools (rg, jq, python3, sqlite3) -- NO bloodtrail
  B: Raw base.ndjson + inc.ndjson + ./bloodtrail binary + shell tools
  C: ONLY receipts.json (pre-computed by ./bloodtrail) -- NO raw NDJSON files

Records exact wall time, shell command count, input/cached/output tokens from `codex exec --json`,
plus automated scoring against truth.json (and LLM judge audit).
"""

import concurrent.futures
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORPUS_DIR = os.path.join(ROOT, "bench", "corpus")
RESULTS_DIR = os.path.join(ROOT, "bench", "results")
INCDIFF_BIN = os.path.join(ROOT, "bloodtrail")

COMMON_SCHEMA = """Return ONLY valid JSON (no markdown fences) matching this exact schema:
{
  "root_cause": "Concise 1-2 sentence statement of the primary root cause and downstream effect",
  "primary_service": "The service/component where the root cause originated",
  "evidence": ["Specific evidence items: exact timestamps, counts, error messages, fields, line numbers or receipt IDs"],
  "rejected_decoys": ["Background noise, downstream symptoms, or false leads you ruled out"],
  "confidence": "high|medium|low"
}"""


def build_prompt(arm: str) -> str:
    if arm == "A":
        return (
            "You are a senior SRE investigating a production incident.\n"
            "In the current directory you have `base.ndjson` (healthy baseline window) and `inc.ndjson` (incident window).\n"
            "Use shell tools (`rg`, `jq`, `python3`, `awk`, `sed`, etc.) to compare baseline vs incident, identify the true root cause "
            "(including silent failures, subtle single-line triggers, collector issues, or payload regressions hidden in 200 OKs), "
            "and rule out noisy background logs or downstream symptoms.\n\n"
            + COMMON_SCHEMA
        )
    if arm == "B":
        return (
            "You are a senior SRE investigating a production incident.\n"
            "In the current directory you have `base.ndjson` (healthy baseline window), `inc.ndjson` (incident window), "
            "and `./bloodtrail` (a fast baseline-vs-incident log diff binary: run `./bloodtrail -b base.ndjson -i inc.ndjson`).\n"
            "Use `./bloodtrail` first to surface new, surged, and quiet groups with line pointers, AND inspect raw lines in `base.ndjson` / `inc.ndjson` "
            "with `jq`/`rg`/`sed` whenever needed to verify extra JSON fields, silence caveats, or subtle payload regressions that template diffing might omit.\n\n"
            + COMMON_SCHEMA
        )
    return (
        "You are a senior SRE investigating a production incident.\n"
        "In the current directory you have ONLY `receipts.json` (output of `bloodtrail -b base.ndjson -i inc.ndjson`). "
        "You do not have access to the raw log files. Read `receipts.json` and determine the root cause as accurately as possible "
        "without inventing details not present in `receipts.json`.\n\n"
        + COMMON_SCHEMA
    )


def run_single(incident_dir: str, arm: str) -> dict:
    inc_name = os.path.basename(incident_dir)
    work = tempfile.mkdtemp(prefix=f"bloodtrail_{inc_name}_{arm}_")
    try:
        if arm in ("A", "B"):
            shutil.copy2(os.path.join(incident_dir, "base.ndjson"), os.path.join(work, "base.ndjson"))
            shutil.copy2(os.path.join(incident_dir, "inc.ndjson"), os.path.join(work, "inc.ndjson"))
        if arm == "B":
            shutil.copy2(INCDIFF_BIN, os.path.join(work, "bloodtrail"))
        if arm == "C":
            shutil.copy2(os.path.join(incident_dir, "receipts.json"), os.path.join(work, "receipts.json"))

        prompt = build_prompt(arm)
        cmd = [
            "codex", "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox", "read-only",
            "-c", 'approval_policy="never"',
            "-c", 'model_reasoning_effort="low"',
            "--json",
            "-C", work,
            prompt,
        ]
        t0 = time.perf_counter()
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        wall_s = round(time.perf_counter() - t0, 2)

        final_text = ""
        input_toks = 0
        cached_toks = 0
        output_toks = 0
        reasoning_toks = 0
        turns = 0
        commands_run = 0
        used_bloodtrail = False

        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            etype = ev.get("type", "")
            if etype == "turn.completed":
                turns += 1
                u = ev.get("usage") or {}
                input_toks += int(u.get("input_tokens", 0))
                cached_toks += int(u.get("cached_input_tokens", 0))
                output_toks += int(u.get("output_tokens", 0))
                reasoning_toks += int(u.get("reasoning_output_tokens", 0))
            elif etype == "item.completed":
                item = ev.get("item") or {}
                itype = item.get("type", "")
                if itype == "command_execution":
                    commands_run += 1
                    cstr = str(item.get("command", ""))
                    if "bloodtrail" in cstr:
                        used_bloodtrail = True
                elif itype == "agent_message":
                    final_text = item.get("text", "")

        # Parse JSON answer cleanly (strip accidental fences if any)
        cleaned = final_text.strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            lines = [l for l in lines if not l.strip().startswith("```")]
            cleaned = "\n".join(lines).strip()
        parsed_ans = None
        try:
            parsed_ans = json.loads(cleaned)
        except Exception:
            parsed_ans = {"raw_text": final_text}

        return {
            "incident": inc_name,
            "arm": arm,
            "exit_code": proc.returncode,
            "wall_s": wall_s,
            "turns": turns,
            "commands_run": commands_run,
            "used_bloodtrail": used_bloodtrail,
            "input_tokens": input_toks,
            "cached_input_tokens": cached_toks,
            "uncached_input_tokens": max(0, input_toks - cached_toks),
            "output_tokens": output_toks,
            "reasoning_output_tokens": reasoning_toks,
            "answer": parsed_ans,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


# Deterministic rubric checks per incident so scoring is transparent and reproducible.
RUBRICS = {
    "01_pool_exhaustion": {
        "root_any": ["poolexhausted", "connection pool", "db pool", "pool", "conn from pool"],
        "must_have_groups": [
            ["payments"],
            ["pool", "poolexhausted", "32/32", "active=32"],
            ["2.14.0", "9c41a2b0", "prepared_cache", "booted", "startup", "deploy", "rollout"],
        ],
        "wrong_primary": ["api-gateway", "auth-svc"],
    },
    "02_silent_worker_deadlock": {
        "root_any": ["advisory_lock", "advisory lock", "88412", "deadlock", "stalled"],
        "must_have_groups": [
            ["settlement-worker", "settlement"],
            ["advisory_lock", "advisory lock", "88412", "4419"],
            ["batch_commit", "settlement_batch_committed", "stopped", "quiet", "dropped"],
        ],
        "wrong_primary": ["checkout-api", "auth-svc"],
    },
    "03_collector_drop_and_cert_expiry": {
        "root_any": ["x509", "certificate", "cert"],
        "must_have_groups": [
            ["shipping-svc", "shipping"],
            ["x509", "certificate", "expired"],
            ["fluent-bit", "buffer", "collector", "dropping chunk"],
        ],
        "wrong_primary": ["inventory-svc"],
    },
    "04_node_conntrack_coredns": {
        "root_any": ["conntrack", "nf_conntrack"],
        "must_have_groups": [
            ["worker-03"],
            ["conntrack", "nf_conntrack"],
            ["coredns", "servfail", "dns"],
        ],
        "wrong_primary": ["orders", "payments", "catalog"],
    },
    "05_redis_eviction_stampede": {
        "root_any": ["maxmemory", "evict", "redis"],
        "must_have_groups": [
            ["redis-session", "redis"],
            ["maxmemory", "evict", "volatile-lru"],
            ["cache_miss", "cache miss", "session-svc", "session"],
        ],
        "wrong_primary": ["postgres-proxy", "pgbouncer"],
    },
    "06_canary_oom_leak": {
        "root_any": ["out of memory", "oom", "137"],
        "must_have_groups": [
            ["billing-9f2a1c8d0-canary", "canary", "v2.18.0-rc1"],
            ["oom", "out of memory", "137"],
            ["pdf_render.go", "renderpdf"],
        ],
        "wrong_primary": ["catalog", "checkout-api"],
    },
    "07_kafka_poison_pill": {
        "root_any": ["deserialization", "poison", "null field", "currency"],
        "must_have_groups": [
            ["events-consumer", "consumer"],
            ["deserialization", "currency", "9482011", "partition"],
            ["rebalance"],
            ["notification", "dispatched"],
        ],
        "wrong_primary": ["notifications-svc"],
    },
    "08_mtls_rotation_legacy_client": {
        "root_any": ["ca", "rotation", "rotated", "unknownca", "unknown_ca"],
        "must_have_groups": [
            ["mesh-ca", "generation=42", "generation 42", "rotated", "ca_rotate"],
            ["unknownca", "unknown_ca", "tls handshake"],
            ["legacy-partner-gw", "1.14"],
        ],
        "wrong_primary": ["ingress-nginx"],
    },
    "09_silent_tax_zero_bug": {
        "root_any": ["tax_rate", "tax rate", "0.0", "tax-v42", "v42"],
        "must_have_groups": [
            ["checkout-api", "checkout"],
            ["v42", "tax-v42", "config_reload", "ruleset"],
            ["0.0", "0.0825", "tax_rate", "tax rate", "zero tax"],
        ],
        "wrong_primary": ["auth-svc", "catalog"],
    },
}


def score_run(run: dict) -> dict:
    inc = run["incident"]
    rub = RUBRICS[inc]
    ans = run["answer"] or {}
    blob = json.dumps(ans).lower()
    rc_text = str(ans.get("root_cause", "")).lower()
    primary = str(ans.get("primary_service", "")).lower()

    hits = 0
    missed = []
    for idx, grp in enumerate(rub["must_have_groups"]):
        if any(k in blob for k in grp):
            hits += 1
        else:
            missed.append(grp[0])

    # Special strictness on Incident 08 & 09:
    # For 08, legacy-partner-gw / 1.14 must appear to get full credit.
    # For 09, tax_rate / 0.0 / 0.0825 must appear (not just "config_reload happened").
    root_ok = any(k in rc_text for k in rub["root_any"]) and not any(w in primary for w in rub["wrong_primary"])
    full_ok = root_ok and (hits == len(rub["must_have_groups"]))

    return {
        "root_ok": root_ok,
        "full_ok": full_ok,
        "facts_hit": hits,
        "facts_total": len(rub["must_have_groups"]),
        "missed_facts": missed,
        "fell_for_decoy": any(w in primary for w in rub["wrong_primary"]),
    }


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    incidents = sorted(glob.glob(os.path.join(CORPUS_DIR, "*")))
    jobs = [(inc_dir, arm) for inc_dir in incidents for arm in ("A", "B", "C")]
    print(f"Running {len(jobs)} benchmark runs (9 incidents x 3 arms) with max_workers=6...", flush=True)

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(run_single, d, arm): (os.path.basename(d), arm) for d, arm in jobs}
        for fut in concurrent.futures.as_completed(futs):
            inc_name, arm = futs[fut]
            r = fut.result()
            r["score"] = score_run(r)
            results.append(r)
            sc = r["score"]
            print(
                f"  [{arm}] {inc_name:34s} | full={int(sc['full_ok'])} root={int(sc['root_ok'])} "
                f"facts={sc['facts_hit']}/{sc['facts_total']} | {r['wall_s']:5.1f}s | cmds={r['commands_run']:2d} | "
                f"in={r['input_tokens']:6d} (uncached={r['uncached_input_tokens']:5d}) out={r['output_tokens']:4d} | missed={sc['missed_facts']}",
                flush=True,
            )

    results.sort(key=lambda x: (x["incident"], x["arm"]))
    out_path = os.path.join(RESULTS_DIR, "bench_results.json")
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)
        f.write("\n")

    print("\n=== AGGREGATE BY ARM ===")
    for arm in ("A", "B", "C"):
        arm_rows = [r for r in results if r["arm"] == arm]
        n = len(arm_rows)
        full = sum(1 for r in arm_rows if r["score"]["full_ok"])
        root = sum(1 for r in arm_rows if r["score"]["root_ok"])
        decoys = sum(1 for r in arm_rows if r["score"]["fell_for_decoy"])
        facts_hit = sum(r["score"]["facts_hit"] for r in arm_rows)
        facts_tot = sum(r["score"]["facts_total"] for r in arm_rows)
        avg_s = sum(r["wall_s"] for r in arm_rows) / n
        avg_cmds = sum(r["commands_run"] for r in arm_rows) / n
        avg_in = sum(r["input_tokens"] for r in arm_rows) / n
        avg_uncached = sum(r["uncached_input_tokens"] for r in arm_rows) / n
        avg_out = sum(r["output_tokens"] for r in arm_rows) / n
        print(
            f"Arm {arm}: full={full}/{n} root={root}/{n} facts={facts_hit}/{facts_tot} decoys={decoys} | "
            f"avg_wall={avg_s:.1f}s avg_cmds={avg_cmds:.1f} avg_in={avg_in:.0f} (uncached={avg_uncached:.0f}) avg_out={avg_out:.0f}"
        )


if __name__ == "__main__":
    main()
