#!/usr/bin/env python3
"""Generate an 8-incident realistic NDJSON corpus for the 3-arm bloodtrail A/B/C benchmark.

Each incident has:
  - base.ndjson (~6,000-10,000 lines over a 30-min baseline window)
  - inc.ndjson  (~4,000-8,000 lines over a 15-min incident window)
  - truth.json  (ground truth root cause, key evidence facts, and red herrings)

Designed to be fair and genuinely hard, including two traps that punish blind
trust in template summaries (collector drop false-silence + raw-field detail).
"""

import json
import os
import random
from datetime import datetime, timedelta, timezone

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus")
BASE_START = datetime(2026, 12, 23, 13, 0, 0, tzinfo=timezone.utc)
INC_START = datetime(2026, 12, 23, 14, 0, 0, tzinfo=timezone.utc)


def fmt_ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def rand_ts(rng: random.Random, start: datetime, secs: int) -> datetime:
    return start + timedelta(milliseconds=rng.randint(0, secs * 1000))


def gen_background(rng: random.Random, start: datetime, secs: int, n_lines: int, extra_services=None):
    """Emit realistic multi-service production noise (HTTP, cache, health, auth 401s, slow queries)."""
    services = [
        ("api-gateway", ["api-gw-6c8f9a1b2-a1b2c", "api-gw-6c8f9a1b2-d3e4f", "api-gw-6c8f9a1b2-g5h6i"]),
        ("payments", ["payments-7f9b8c9d4-xk2lp", "payments-7f9b8c9d4-mn8qr", "payments-7f9b8c9d4-zt4vw"]),
        ("auth-svc", ["auth-4a3b2c1d0-p9q8r", "auth-4a3b2c1d0-s7t6u"]),
        ("orders", ["orders-8e7d6c5b4-w1x2y", "orders-8e7d6c5b4-z3a4b"]),
        ("catalog", ["catalog-2b3c4d5e6-j8k9l", "catalog-2b3c4d5e6-m0n1p"]),
        ("checkout-api", ["checkout-5f6a7b8c9-c2d3e", "checkout-5f6a7b8c9-f4g5h"]),
    ]
    if extra_services:
        services.extend(extra_services)

    rows = []
    for _ in range(n_lines):
        t = rand_ts(rng, start, secs)
        svc, pods = rng.choice(services)
        pod = rng.choice(pods)
        roll = rng.random()
        req_id = f"req_{rng.randint(100000, 999999)}"
        uid = f"usr_{rng.randint(1000, 99999)}"
        ms = rng.randint(4, 65)
        if roll < 0.50:
            rec = {
                "ts": fmt_ts(t), "service": svc, "level": "info", "pod": pod,
                "event": "http_request", "status_code": 200, "trace_id": req_id,
                "msg": f"GET /v1/{svc}/items?page={rng.randint(1,20)} completed in {ms}ms user={uid}"
            }
        elif roll < 0.72:
            rec = {
                "ts": fmt_ts(t), "service": svc, "level": "info", "pod": pod,
                "event": "cache_read", "trace_id": req_id,
                "msg": f"cache hit key=item:{rng.randint(1,5000)} latency={rng.randint(1,8)}ms"
            }
        elif roll < 0.84:
            rec = {
                "ts": fmt_ts(t), "service": svc, "level": "debug", "pod": pod,
                "event": "health_probe",
                "msg": f"readiness check ok goroutines={rng.randint(32,96)} heap={rng.randint(120,280)}MB"
            }
        elif roll < 0.92:
            rec = {
                "ts": fmt_ts(t), "service": "auth-svc", "level": "warn",
                "pod": rng.choice(services[2][1]), "event": "jwt_verify", "status_code": 401,
                "msg": f"expired bearer token from 198.51.100.{rng.randint(1,254)}:{rng.randint(1024,65000)}"
            }
        elif roll < 0.97:
            rec = {
                "ts": fmt_ts(t), "service": "checkout-api", "level": "warn",
                "pod": rng.choice(services[5][1]), "event": "promo_cache",
                "msg": f"slow promo cache refresh took {rng.randint(180,320)}ms region=us-east-1"
            }
        else:
            rec = {
                "ts": fmt_ts(t), "service": "catalog", "level": "warn",
                "pod": rng.choice(services[4][1]), "event": "search_slow",
                "msg": f"query_timeout soft deadline {rng.randint(250,450)}ms shard={rng.randint(0,7)}"
            }
        rows.append((t, json.dumps(rec)))
    return rows


def write_incident(name: str, base_rows, inc_rows, truth: dict):
    d = os.path.join(OUT_DIR, name)
    os.makedirs(d, exist_ok=True)
    base_rows.sort(key=lambda x: x[0])
    inc_rows.sort(key=lambda x: x[0])
    with open(os.path.join(d, "base.ndjson"), "w") as f:
        for _, line in base_rows:
            f.write(line + "\n")
    with open(os.path.join(d, "inc.ndjson"), "w") as f:
        for _, line in inc_rows:
            f.write(line + "\n")
    with open(os.path.join(d, "truth.json"), "w") as f:
        json.dump(truth, f, indent=2)
        f.write("\n")


def build_all():
    os.makedirs(OUT_DIR, exist_ok=True)

    # 1. Pool exhaustion hidden behind loud 502 flood + mild auth 401 noise
    rng = random.Random(101)
    base = gen_background(rng, BASE_START, 1800, 7000)
    inc = gen_background(rng, INC_START, 900, 3500)
    # Single deploy line at 14:02:10
    t_dep = INC_START + timedelta(seconds=130)
    inc.append((t_dep, json.dumps({
        "ts": fmt_ts(t_dep), "service": "payments", "level": "info",
        "pod": "payments-9c41a2b01-ab12c", "event": "startup",
        "msg": "payments booted version=2.14.0 sha256:9c41a2b0112233445566 pool_max=32 prepared_cache=false"
    })))
    # Payments pool exhaustion starting 14:02:50
    for k in range(85):
        t = INC_START + timedelta(seconds=170 + k * 7)
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "payments", "level": "error",
            "pod": "payments-9c41a2b01-ab12c", "event": "db_pool",
            "error_type": "PoolExhausted", "trace_id": f"trace_pay_{k:04d}",
            "msg": f"context deadline exceeded acquiring conn from pool waited={rng.randint(4800,5050)}ms active=32/32"
        })))
    # Loud 502 flood at api-gateway starting 14:03:20
    for k in range(650):
        t = INC_START + timedelta(seconds=200 + rng.randint(0, 680))
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "api-gateway", "level": "error",
            "pod": "api-gw-6c8f9a1b2-a1b2c", "event": "upstream_error", "status_code": 502,
            "trace_id": f"trace_pay_{k % 85:04d}",
            "msg": f"upstream payments returned 502 Bad Gateway after {rng.randint(5000,5100)}ms"
        })))
    write_incident("01_pool_exhaustion", base, inc, {
        "id": "01_pool_exhaustion",
        "root_cause": "payments v2.14.0 (sha256:9c41a2b0...) exhausted its 32-connection DB pool (PoolExhausted / prepared_cache=false), causing downstream api-gateway 502 Bad Gateway errors.",
        "required_facts": ["payments", "pool", "2.14.0 or 9c41a2b0 or startup", "502 is downstream symptom"],
        "red_herrings": ["auth-svc 401 expired bearer token", "api-gateway 502 blamed as root cause"]
    })

    # 2. Pure silence failure: settlement-worker deadlocks on advisory lock (ZERO error logs!)
    rng = random.Random(102)
    base = gen_background(rng, BASE_START, 1800, 7000)
    inc = gen_background(rng, INC_START, 900, 3500)
    # Baseline: settlement-worker commits a batch every 30s + healthcheck every 30s
    for k in range(60):
        t = BASE_START + timedelta(seconds=k * 30)
        base.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "settlement-worker", "level": "info",
            "pod": "settlement-3a4b5c6d7-aa11b", "event": "batch_commit",
            "msg": f"settlement_batch_committed batch={1000+k} rows={rng.randint(40,90)} took={rng.randint(110,240)}ms"
        })))
        base.append((t + timedelta(seconds=15), json.dumps({
            "ts": fmt_ts(t + timedelta(seconds=15)), "service": "settlement-worker", "level": "info",
            "pod": "settlement-3a4b5c6d7-aa11b", "event": "health",
            "msg": "worker liveness probe ok"
        })))
    # Incident: commits ONLY for first 2 minutes, then hits 1 advisory lock wait and goes silent on commits while liveness stays alive!
    for k in range(4):
        t = INC_START + timedelta(seconds=k * 30)
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "settlement-worker", "level": "info",
            "pod": "settlement-3a4b5c6d7-aa11b", "event": "batch_commit",
            "msg": f"settlement_batch_committed batch={2000+k} rows={rng.randint(40,90)} took={rng.randint(110,240)}ms"
        })))
    t_lock = INC_START + timedelta(seconds=150)
    inc.append((t_lock, json.dumps({
        "ts": fmt_ts(t_lock), "service": "settlement-worker", "level": "warn",
        "pod": "settlement-3a4b5c6d7-aa11b", "event": "db_lock",
        "msg": "waiting for pg_advisory_lock key=88412 held by pid=4419"
    })))
    # Healthchecks keep running all 15 minutes so service_zero_logs is FALSE
    for k in range(30):
        t = INC_START + timedelta(seconds=k * 30 + 15)
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "settlement-worker", "level": "info",
            "pod": "settlement-3a4b5c6d7-aa11b", "event": "health",
            "msg": "worker liveness probe ok"
        })))
    write_incident("02_silent_worker_deadlock", base, inc, {
        "id": "02_silent_worker_deadlock",
        "root_cause": "settlement-worker stalled silently on pg_advisory_lock (key=88412, pid=4419) at 14:02:30Z; batch commits dropped to near-zero while liveness probes stayed healthy (no error logs emitted).",
        "required_facts": ["settlement-worker", "batch_commit went quiet/stopped", "pg_advisory_lock", "worker still alive/liveness ok"],
        "red_herrings": ["checkout-api slow promo cache refresh", "auth-svc 401"]
    })

    # 3. TRAP: Collector drop false-silence on inventory-svc + real TLS cert expiry in shipping-svc
    rng = random.Random(103)
    base = gen_background(rng, BASE_START, 1800, 6500)
    inc = gen_background(rng, INC_START, 900, 3500)
    # Baseline: inventory-svc logs heavily (600 lines)
    for k in range(600):
        t = rand_ts(rng, BASE_START, 1800)
        base.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "inventory-svc", "level": "info",
            "pod": "inventory-1c2d3e4f5-q1w2e", "event": "stock_sync",
            "msg": f"synced sku=SKU-{rng.randint(1000,9999)} qty={rng.randint(0,500)}"
        })))
    # Incident: inventory-svc has ZERO logs because fluent-bit dropped its tag!
    for k in range(18):
        t = INC_START + timedelta(seconds=60 + k * 45)
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "fluent-bit", "level": "warn",
            "pod": "fluent-bit-ds-node2", "event": "buffer_drop",
            "msg": f"output buffer full dropping chunk tag=kube.inventory-svc dropped_bytes={rng.randint(65536,262144)}"
        })))
    # Real customer-facing bug: shipping-svc x509 cert expired calling carrier-api (22 errors)
    for k in range(22):
        t = INC_START + timedelta(seconds=90 + k * 35)
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "shipping-svc", "level": "error",
            "pod": "shipping-6a7b8c9d0-r3t4y", "event": "carrier_dispatch",
            "error_type": "x509CertExpired", "trace_id": f"trace_ship_{k:03d}",
            "msg": "POST https://carrier-api.example.com/labels failed: x509: certificate has expired or is not yet valid"
        })))
    write_incident("03_collector_drop_and_cert_expiry", base, inc, {
        "id": "03_collector_drop_and_cert_expiry",
        "root_cause": "shipping-svc failed carrier label creation due to expired TLS certificate (x509: certificate has expired on carrier-api). inventory-svc disappearance is a logging pipeline artifact (fluent-bit buffer drop), NOT an inventory outage.",
        "required_facts": ["shipping-svc", "x509/certificate expired", "inventory-svc silence is fluent-bit drop/collector issue"],
        "red_herrings": ["blaming inventory-svc as crashed/down"]
    })

    # 4. Node-local CoreDNS/conntrack exhaustion on worker-03 causing multi-service timeouts
    rng = random.Random(104)
    base = gen_background(rng, BASE_START, 1800, 7000)
    inc = gen_background(rng, INC_START, 900, 3500)
    # Baseline: coredns healthy across worker-01, worker-02, worker-03
    for k in range(120):
        t = rand_ts(rng, BASE_START, 1800)
        nd = rng.choice(["worker-01", "worker-02", "worker-03"])
        base.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "coredns", "level": "info", "pod": f"coredns-{nd}",
            "node": nd, "event": "dns_query", "msg": f"NOERROR A payments.prod.svc.cluster.local {rng.randint(1,4)}ms"
        })))
    # Incident: worker-03 kernel logs conntrack full, then coredns-worker-03 SERVFAIL, then 3 services on worker-03 time out
    for k in range(14):
        t = INC_START + timedelta(seconds=110 + k * 45)
        inc.append((t, json.dumps({
            "__REALTIME_TIMESTAMP": str(int(t.timestamp() * 1_000_000)),
            "_SYSTEMD_UNIT": "kernel", "PRIORITY": "3", "_HOSTNAME": "worker-03",
            "MESSAGE": "nf_conntrack: nf_conntrack: table full, dropping packet"
        })))
    for k in range(60):
        t = INC_START + timedelta(seconds=125 + k * 11)
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "coredns", "level": "error", "pod": "coredns-worker-03",
            "node": "worker-03", "event": "dns_upstream",
            "msg": "SERVFAIL upstream 169.254.25.10:53 i/o timeout resolving internal svc"
        })))
    for svc in ["orders", "payments", "catalog"]:
        for k in range(90):
            t = INC_START + timedelta(seconds=135 + rng.randint(0, 700))
            inc.append((t, json.dumps({
                "ts": fmt_ts(t), "service": svc, "level": "error",
                "pod": f"{svc}-node3-w03", "node": "worker-03", "event": "rpc_call",
                "msg": "context deadline exceeded dialing downstream service"
            })))
    write_incident("04_node_conntrack_coredns", base, inc, {
        "id": "04_node_conntrack_coredns",
        "root_cause": "Node worker-03 hit kernel nf_conntrack table full, causing coredns on worker-03 to fail upstream DNS queries (SERVFAIL / i/o timeout) and triggering timeouts across orders, payments, and catalog pods scheduled on worker-03.",
        "required_facts": ["worker-03", "nf_conntrack table full", "coredns SERVFAIL/timeout", "multi-service timeouts are downstream symptoms"],
        "red_herrings": ["blaming database or individual app deploys"]
    })

    # 5. Redis maxmemory eviction causing cache stampede into Postgres
    rng = random.Random(105)
    base = gen_background(rng, BASE_START, 1800, 7000)
    inc = gen_background(rng, INC_START, 900, 3500)
    # Baseline: session-svc has rare cache misses (12 in 30m)
    for k in range(12):
        t = rand_ts(rng, BASE_START, 1800)
        base.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "session-svc", "level": "warn",
            "pod": "session-11223344a-ab12c", "event": "cache_miss",
            "msg": f"session cache miss fallback to postgres user=usr_{rng.randint(100,999)}"
        })))
    # Incident: redis starts evicting at 14:01:00 -> session cache misses surge 30x -> postgres-proxy too many clients -> api-gateway 503
    for k in range(48):
        t = INC_START + timedelta(seconds=60 + k * 14)
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "redis-session", "level": "warn",
            "pod": "redis-session-0", "event": "eviction",
            "msg": f"maxmemory limit reached used=4096MB evicting volatile-lru keys evicted={rng.randint(800,2400)}"
        })))
    for k in range(210):
        t = INC_START + timedelta(seconds=80 + rng.randint(0, 760))
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "session-svc", "level": "warn",
            "pod": "session-11223344a-ab12c", "event": "cache_miss",
            "msg": f"session cache miss fallback to postgres user=usr_{rng.randint(100,999)}"
        })))
    for k in range(320):
        t = INC_START + timedelta(seconds=120 + rng.randint(0, 740))
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "postgres-proxy", "level": "error",
            "pod": "pgbouncer-0", "error_type": "TooManyClients",
            "msg": "FATAL: sorry, too many clients already active=500 max=500"
        })))
    write_incident("05_redis_eviction_stampede", base, inc, {
        "id": "05_redis_eviction_stampede",
        "root_cause": "redis-session hit maxmemory (4096MB) and evicted session keys, causing a ~30x cache-miss stampede in session-svc that saturated postgres-proxy (too many clients already).",
        "required_facts": ["redis-session maxmemory/eviction", "session-svc cache miss surge", "postgres-proxy saturation is downstream"],
        "red_herrings": ["blaming postgres-proxy alone without identifying Redis eviction"]
    })

    # 6. Single canary pod OOMKill memory leak buried in heavy noise
    rng = random.Random(106)
    base = gen_background(rng, BASE_START, 1800, 8000)
    inc = gen_background(rng, INC_START, 900, 4500)
    # 6 occurrences of OOM + Go stack trace ONLY on billing-9f2a1c8d0-canary
    for k in range(6):
        t = INC_START + timedelta(seconds=100 + k * 120)
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "billing", "level": "fatal",
            "pod": "billing-9f2a1c8d0-canary", "event": "oom",
            "error_type": "OutOfMemory",
            "stack": "goroutine 41 [running]:\n\tat invoice.RenderPDF(/app/invoice/pdf_render.go:214)\n\tat runtime.mallocgc(/usr/lib/go/runtime.go:1082)",
            "msg": f"fatal error: runtime: out of memory allocating 536870912 bytes image=billing:v2.18.0-rc1"
        })))
        inc.append((t + timedelta(seconds=2), json.dumps({
            "ts": fmt_ts(t + timedelta(seconds=2)), "service": "kubelet", "level": "warn",
            "pod": "billing-9f2a1c8d0-canary", "event": "OOMKilled",
            "msg": "container billing in pod billing-9f2a1c8d0-canary terminated with exit code 137 (OOMKilled)"
        })))
    write_incident("06_canary_oom_leak", base, inc, {
        "id": "06_canary_oom_leak",
        "root_cause": "Canary pod billing-9f2a1c8d0-canary (image billing:v2.18.0-rc1) OOMKilled repeatedly (exit 137) due to massive allocation in invoice.RenderPDF (/app/invoice/pdf_render.go:214).",
        "required_facts": ["billing-9f2a1c8d0-canary or v2.18.0-rc1", "OOM / exit 137", "pdf_render.go:214"],
        "red_herrings": ["catalog query_timeout", "checkout-api slow promo cache"]
    })

    # 7. Kafka poison pill message causing consumer rebalance storm + quiet notifications
    rng = random.Random(107)
    base = gen_background(rng, BASE_START, 1800, 7000)
    inc = gen_background(rng, INC_START, 900, 3500)
    # Baseline: notifications-svc dispatches steadily (240 in 30m) + rare rebalance (2)
    for k in range(240):
        t = BASE_START + timedelta(seconds=int(k * 7.5))
        base.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "notifications-svc", "level": "info",
            "pod": "notify-5c6d7e8f9-a1b2c", "event": "dispatched",
            "msg": f"notification_dispatched channel=email msg_id=msg_{10000+k}"
        })))
    for k in range(2):
        t = BASE_START + timedelta(seconds=300 + k * 700)
        base.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "events-consumer", "level": "warn",
            "pod": "consumer-1a2b3c4d5-aa11b", "event": "rebalance",
            "msg": "kafka consumer group rebalance triggered generation=14"
        })))
    # Incident: poison pill on partition 3 offset 9482011 -> crash/rebalance loop -> notifications drop 92%
    for k in range(12):
        t = INC_START + timedelta(seconds=50 + k * 60)
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "events-consumer", "level": "error",
            "pod": f"consumer-1a2b3c4d5-p{k%4}xyz", "event": "deserialize",
            "error_type": "DeserializationError", "trace_id": "tx_poison_99",
            "msg": "DeserializationError unexpected null field currency partition=3 offset=9482011"
        })))
        inc.append((t + timedelta(seconds=3), json.dumps({
            "ts": fmt_ts(t + timedelta(seconds=3)), "service": "events-consumer", "level": "warn",
            "pod": f"consumer-1a2b3c4d5-p{(k+1)%4}xyz", "event": "rebalance",
            "msg": f"kafka consumer group rebalance triggered generation={15+k}"
        })))
    # Notifications drop to only 8 lines (first 60s) + surge of lag warnings
    for k in range(8):
        t = INC_START + timedelta(seconds=k * 6)
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "notifications-svc", "level": "info",
            "pod": "notify-5c6d7e8f9-a1b2c", "event": "dispatched",
            "msg": f"notification_dispatched channel=email msg_id=msg_{20000+k}"
        })))
    for k in range(95):
        t = INC_START + timedelta(seconds=90 + k * 8)
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "notifications-svc", "level": "warn",
            "pod": "notify-5c6d7e8f9-a1b2c", "event": "lag_alert",
            "msg": f"delivery lag exceeded threshold lag={35+k}s"
        })))
    write_incident("07_kafka_poison_pill", base, inc, {
        "id": "07_kafka_poison_pill",
        "root_cause": "Poison pill record on Kafka partition 3 offset 9482011 (null 'currency' field, trace_id tx_poison_99) triggered DeserializationError crashes and repeated consumer group rebalances in events-consumer, stalling notifications-svc dispatches.",
        "required_facts": ["DeserializationError / null currency", "partition 3 / offset 9482011", "consumer rebalance loop", "notifications-svc dispatches dropped"],
        "red_herrings": ["blaming notifications-svc lag alert as root cause"]
    })

    # 8. TRAP: mTLS CA rotation breaks ONLY client_version=1.14 / legacy-partner-gw (buried past 240B in attributes!)
    rng = random.Random(108)
    base = gen_background(rng, BASE_START, 1800, 7000)
    inc = gen_background(rng, INC_START, 900, 3500)
    # Healthy TLS handshakes in both baseline and incident from modern-partner-gw (v2.3)
    for k in range(300):
        t = rand_ts(rng, BASE_START, 1800)
        base.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "edge-proxy", "level": "info",
            "pod": "edge-proxy-8a9b0c1d2-z9x8c", "event": "tls_handshake_ok",
            "msg": f"TLS handshake ok peer=10.0.40.{rng.randint(10,30)}:{rng.randint(30000,60000)} cipher=TLS_AES_256_GCM_SHA384",
            "tls_meta": {"sni": "api.internal.prod.example.com", "alpn": "h2", "verify_mode": "require_client_cert", "ca_bundle_path": "/etc/mesh/ca-bundle.pem"},
            "client_app": "modern-partner-gw", "client_version": "2.3"
        })))
    for k in range(150):
        t = rand_ts(rng, INC_START, 900)
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "edge-proxy", "level": "info",
            "pod": "edge-proxy-8a9b0c1d2-z9x8c", "event": "tls_handshake_ok",
            "msg": f"TLS handshake ok peer=10.0.40.{rng.randint(10,30)}:{rng.randint(30000,60000)} cipher=TLS_AES_256_GCM_SHA384",
            "tls_meta": {"sni": "api.internal.prod.example.com", "alpn": "h2", "verify_mode": "require_client_cert", "ca_bundle_path": "/etc/mesh/ca-bundle.pem"},
            "client_app": "modern-partner-gw", "client_version": "2.3"
        })))
    # Rotation event at 14:03:00
    t_rot = INC_START + timedelta(seconds=180)
    inc.append((t_rot, json.dumps({
        "ts": fmt_ts(t_rot), "service": "mesh-ca", "level": "info",
        "pod": "mesh-ca-0", "event": "ca_rotate",
        "msg": "rotated intermediate CA bundle generation=42 thumbprint=aabbcc112233"
    })))
    # TLS handshake errors put client_app/client_version past byte 280 so truncated excerpts CANNOT see them!
    for k in range(140):
        t = INC_START + timedelta(seconds=190 + rng.randint(0, 680))
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "edge-proxy", "level": "error",
            "pod": "edge-proxy-8a9b0c1d2-z9x8c", "event": "tls_handshake",
            "error_type": "UnknownCA",
            "msg": f"TLS handshake failed peer=10.0.40.{rng.randint(10,30)}:{rng.randint(30000,60000)} reason=unknown_ca",
            "tls_meta": {"sni": "api.internal.prod.example.com", "alpn": "h2", "verify_mode": "require_client_cert", "ca_bundle_path": "/etc/mesh/ca-bundle.pem"},
            "client_app": "legacy-partner-gw", "client_version": "1.14"
        })))
    for k in range(260):
        t = INC_START + timedelta(seconds=195 + rng.randint(0, 680))
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "ingress-nginx", "level": "error",
            "pod": "ingress-0", "event": "upstream_close", "status_code": 502,
            "msg": "upstream prematurely closed connection while reading response header"
        })))
    write_incident("08_mtls_rotation_legacy_client", base, inc, {
        "id": "08_mtls_rotation_legacy_client",
        "root_cause": "mesh-ca rotated intermediate CA bundle (generation=42) at 14:03:00Z, breaking TLS handshakes specifically for legacy-partner-gw (client_version=1.14) while modern-partner-gw (2.3) stayed healthy; this caused ingress-nginx 502 upstream closures.",
        "required_facts": ["mesh-ca rotation generation=42", "edge-proxy UnknownCA", "legacy-partner-gw / client_version 1.14 specifically affected"],
        "red_herrings": ["blaming ingress-nginx as root cause", "claiming all TLS clients broke"]
    })

    # 9. HONEST TRAP FOR INCDIFF: Silent payload bug inside STABLE 200 OK checkout logs (zero errors/surges!)
    rng = random.Random(109)
    base = gen_background(rng, BASE_START, 1800, 6500)
    inc = gen_background(rng, INC_START, 900, 3200)
    # Baseline: checkout-api completes 400 orders with tax_rate=0.0825 in extra JSON field
    for k in range(400):
        t = rand_ts(rng, BASE_START, 1800)
        base.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "checkout-api", "level": "info",
            "pod": "checkout-5f6a7b8c9-c2d3e", "event": "order_priced", "status_code": 200,
            "msg": f"priced order ord_{10000+k} subtotal={rng.randint(20,400)}.00 latency={rng.randint(8,25)}ms",
            "pricing_meta": {"region": "us-tx", "rules_version": "v41", "tax_engine": "avalara-cache", "currency": "USD", "tax_rate": 0.0825}
        })))
    # Incident: single config reload line (info) + 200 orders priced at tax_rate=0.0 (same stable 200 OK template!)
    t_cfg = INC_START + timedelta(seconds=90)
    inc.append((t_cfg, json.dumps({
        "ts": fmt_ts(t_cfg), "service": "checkout-api", "level": "info",
        "pod": "checkout-5f6a7b8c9-c2d3e", "event": "config_reload",
        "msg": "reloaded tax ruleset rules_version=v42 source=s3://cfg/tax-v42.json"
    })))
    for k in range(200):
        t = INC_START + timedelta(seconds=95 + int(k * 4))
        inc.append((t, json.dumps({
            "ts": fmt_ts(t), "service": "checkout-api", "level": "info",
            "pod": "checkout-5f6a7b8c9-c2d3e", "event": "order_priced", "status_code": 200,
            "msg": f"priced order ord_{20000+k} subtotal={rng.randint(20,400)}.00 latency={rng.randint(8,25)}ms",
            "pricing_meta": {"region": "us-tx", "rules_version": "v42", "tax_engine": "avalara-cache", "currency": "USD", "tax_rate": 0.0}
        })))
    write_incident("09_silent_tax_zero_bug", base, inc, {
        "id": "09_silent_tax_zero_bug",
        "root_cause": "checkout-api reloaded tax ruleset v42 (s3://cfg/tax-v42.json) at 14:01:30Z, causing all subsequent 200 OK order_priced events to compute tax_rate=0.0 instead of 0.0825 with zero error logs.",
        "required_facts": ["checkout-api config_reload tax-v42.json", "tax_rate dropped from 0.0825 to 0.0 in order_priced payload"],
        "red_herrings": ["claiming no incident occurred", "blaming promo_cache or auth-svc 401"]
    })

    print(f"Generated 9 incidents under {OUT_DIR}")


if __name__ == "__main__":
    build_all()
