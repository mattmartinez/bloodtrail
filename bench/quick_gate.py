#!/usr/bin/env python3
"""Fast offline regression gate for bloodtrail and btfetch.

Runs with zero downloads in about 10 seconds and fails nonzero if any gate regresses:
  1. Word flips (8 of 8 noticed)
  2. Blind spots (latency, version/field shift, deploy line move, unequal windows,
     logfmt level in Loki, invalid UTF-8 byte, midnight date rollover,
     failing-lines shared factor, step-change onset)
  3. 49 real log formats (49/49 found, 0 refused, 47/49 timestamps, 49/49 levels,
     24/49 services, 0 noise, no_timestamps status on timeless formats)
  4. btfetch contiguous windows, repeated timestamps, and automatic step-back (4/4)
  5. Short digest format, show subcommand, and no-clear-change behavior
"""

from __future__ import annotations

import argparse
import datetime as dt
import http.server
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor

UTC = dt.timezone.utc
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_BIN = os.path.join(ROOT, "bloodtrail")
DEFAULT_BTFETCH = os.path.join(ROOT, "skills", "bloodtrail", "scripts", "btfetch")


def run_bt(bin_path: str, args: list[str]) -> tuple[int, str, str]:
    proc = subprocess.run([bin_path, *args], capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def run_diff_json(bin_path: str, base_p: str, inc_p: str, extra: list[str] | None = None) -> tuple[int, dict]:
    args = ["--compact", "-b", base_p, "-i", inc_p] + (extra or [])
    rc, out, err = run_bt(bin_path, args)
    if rc not in (0, 3):
        raise AssertionError(f"bloodtrail exited {rc}: {err[:300]}")
    return rc, json.loads(out)


def iso_ms(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def to_ns(t: dt.datetime) -> int:
    return int(t.timestamp()) * 10**9 + t.microsecond * 1000


def check_word_flips(bin_path: str, tmp: str) -> list[str]:
    cases = {
        "placed_failed": ("order placed id=%d", "order failed id=%d"),
        "accepted_declined": ("card %d accepted by processor", "card %d declined by processor"),
        "connected_refused": ("db connection %d established ok", "db connection %d refused badly"),
        "up_down": ("health check %d is UP", "health check %d is DOWN"),
    }
    missed: list[str] = []
    for name, (good, bad) in cases.items():
        for java in (0, 1):
            bp = os.path.join(tmp, f"{name}.{java}.base")
            ip = os.path.join(tmp, f"{name}.{java}.inc")
            for path, hour, is_inc in ((bp, 13, False), (ip, 14, True)):
                rng = random.Random(9 if is_inc else 8)
                with open(path, "w", encoding="utf-8") as f:
                    for i in range(600):
                        t = dt.datetime(2026, 12, 23, hour, 0, tzinfo=UTC) + dt.timedelta(seconds=i)
                        msg = (bad if is_inc and i >= 300 else good) % rng.randint(1, 10**6)
                        if java:
                            f.write(f"{t:%Y-%m-%dT%H:%M:%S}Z INFO [main] com.acme.Orders - {msg}\n")
                        else:
                            f.write(json.dumps({"ts": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "service": "orders", "level": "info", "msg": msg}) + "\n")
            _, rep = run_diff_json(bin_path, bp, ip)
            if not any(g["bucket"] != "stable" for g in rep["groups"]):
                missed.append(f"{name}.{java}")
    print(f"word flips: {8 - len(missed)}/8 noticed" + (f" (missed: {missed})" if missed else ""))
    return [f"word flips missed: {missed}"] if missed else []


def check_blind_spots(bin_path: str, tmp: str) -> list[str]:
    errs: list[str] = []
    b0 = dt.datetime(2026, 12, 23, 13, 0, tzinfo=UTC)
    i0 = dt.datetime(2026, 12, 23, 14, 0, tzinfo=UTC)

    def write_case(name: str, mk, n: int = 600) -> tuple[str, str]:
        paths = []
        for tag, start, inc in (("base", b0, False), ("inc", i0, True)):
            rng = random.Random(5 if inc else 6)
            p = os.path.join(tmp, f"{name}.{tag}.log")
            with open(p, "w", encoding="utf-8") as f:
                for idx in range(n):
                    t = start + dt.timedelta(seconds=idx + rng.random())
                    f.write(mk(t, inc and idx >= n // 2, rng) + "\n")
            paths.append(p)
        return paths[0], paths[1]

    # 1. Latency shift
    bp, ip = write_case("latency", lambda t, bad, r: json.dumps({
        "ts": iso_ms(t), "service": "payments", "level": "info",
        "msg": f"request completed in {r.randint(6000, 9000) if bad else r.randint(8, 20)}ms",
    }))
    _, rep = run_diff_json(bin_path, bp, ip)
    if not any(g["bucket"] == "shifted" and g.get("shift") for g in rep["groups"]):
        errs.append("blind/latency: failed to detect latency shift")

    # 2. Hidden field shift (version/tax_rate)
    bp, ip = write_case("version", lambda t, bad, r: json.dumps({
        "ts": iso_ms(t), "service": "payments", "level": "info", "msg": "checkout finished",
        "version": "v2.14.0" if bad else "v2.13.4",
        "region": "us-east-1b" if bad else r.choice(["us-east-1a", "us-east-1b", "us-east-1c"]),
        "tax_rate": 0 if bad else 8.25,
    }))
    _, rep = run_diff_json(bin_path, bp, ip)
    if not any(g["bucket"] == "shifted" and g.get("shift") for g in rep["groups"]):
        errs.append("blind/version: failed to detect version/tax_rate shift")

    # 3. Deploy line-number move produces zero false new errors
    def mk_deploy(t, _bad, r, inc):
        if r.random() < 0.1:
            return json.dumps({
                "ts": iso_ms(t), "service": "payments", "level": "error", "msg": "coupon lookup failed",
                "stack": f"at com.acme.Coupon.find(Coupon.java:{118 if inc else 102})",
            })
        return json.dumps({"ts": iso_ms(t), "service": "payments", "level": "info", "msg": "request completed"})

    bp = os.path.join(tmp, "deploy.base.log")
    ip = os.path.join(tmp, "deploy.inc.log")
    for p, start, inc in ((bp, b0, False), (ip, i0, True)):
        rng = random.Random(5 if inc else 6)
        with open(p, "w", encoding="utf-8") as f:
            for idx in range(600):
                f.write(mk_deploy(start + dt.timedelta(seconds=idx), False, rng, inc) + "\n")
    _, rep = run_diff_json(bin_path, bp, ip)
    if any(g["bucket"] != "stable" for g in rep["groups"]):
        errs.append(f"blind/deploy: line-number shift produced {len(rep['groups'])} false groups")

    # 4. Unequal windows (60m vs 10m) with comma-ms plain timestamps
    bp = os.path.join(tmp, "unequal.base.log")
    ip = os.path.join(tmp, "unequal.inc.log")
    rng = random.Random(1)
    for p, start, secs in ((bp, b0, 3600), (ip, i0, 600)):
        with open(p, "w", encoding="utf-8") as f:
            for idx in range(secs):
                t = start + dt.timedelta(seconds=idx)
                msg = f"worker processed job {rng.randint(1, 10**6)}" if rng.random() < 0.5 else "cache refreshed"
                f.write(f"{t:%Y-%m-%d %H:%M:%S},000 INFO {msg}\n")
    _, rep = run_diff_json(bin_path, bp, ip)
    if any(g["bucket"] != "stable" for g in rep["groups"]):
        errs.append("blind/unequal: unequal healthy windows produced false changes")

    # 5. logfmt level inside Loki JSON line
    bp, ip = write_case("logfmt_level", lambda t, bad, _r: json.dumps({
        "ts": str(to_ns(t)), "labels": {"service": "payments"},
        "line": f'ts={iso_ms(t)} level={"error" if bad else "info"} msg="{"pool exhausted, 50 of 50 in use" if bad else "ok"}"',
    }))
    _, rep = run_diff_json(bin_path, bp, ip)
    if not any(g["level"] == "error" and "pool exhausted" in g["template"] for g in rep["groups"]):
        errs.append("blind/logfmt_level: failed to read error level inside Loki logfmt line")

    # 6. Invalid UTF-8 byte tolerance
    bp, ip = write_case("badbyte", lambda t, bad, _r: json.dumps({
        "ts": iso_ms(t), "service": "payments", "level": "error" if bad else "info", "msg": "db down" if bad else "ok",
    }))
    with open(ip, "ab") as f:
        f.write(b'{"service":"payments","msg":"GET /\xff\xfe"}\n')
    rc, rep = run_diff_json(bin_path, bp, ip)
    if rc != 0 or not any("db down" in g["template"] for g in rep["groups"]):
        errs.append("blind/badbyte: invalid UTF-8 byte prevented diffing")

    # 7. Midnight date rollover (Java + klog)
    for klog, tag in ((False, "java"), (True, "klog")):
        bp = os.path.join(tmp, f"mid.{tag}.base")
        ip = os.path.join(tmp, f"mid.{tag}.inc")
        for p, start, seed in (
            (bp, dt.datetime(2026, 12, 23, 23, 40, tzinfo=UTC), 4),
            (ip, dt.datetime(2026, 12, 24, 0, 5, tzinfo=UTC), 5),
        ):
            rng = random.Random(seed)
            with open(p, "w", encoding="utf-8") as f:
                for idx in range(900):
                    t = start + dt.timedelta(seconds=idx)
                    m = rng.choice([
                        f"order placed id={rng.randint(1, 10**6)}",
                        f"cache refreshed entries={rng.randint(10, 99)}",
                        "heartbeat ok",
                    ])
                    line = f"I{t:%m%d %H:%M:%S}.000001 1 server.go:88] {m}" if klog else f"{t:%Y-%m-%d %H:%M:%S},123 INFO [main] com.acme.Orders - {m}"
                    f.write(json.dumps({"ts": str(to_ns(t)), "labels": {"service": "orders"}, "line": line}) + "\n")
        _, rep = run_diff_json(bin_path, bp, ip)
        if any(g["bucket"] != "stable" for g in rep["groups"]):
            errs.append(f"blind/dates/{tag}: midnight rollover produced false changes")

    # 8. Failing-lines shared factor
    zones = ["us-east-1a", "us-east-1b", "us-east-1c"]

    def write_common(path: str, start: dt.datetime, cause: str | None, seed: int) -> None:
        rng = random.Random(seed)
        with open(path, "w", encoding="utf-8") as f:
            for idx in range(3000):
                t = (start + dt.timedelta(seconds=idx * 0.4)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                z = rng.choice(zones)
                v = rng.choice(["v2.13.4", "v2.13.4", "v2.14.0"]) if cause else "v2.13.4"
                tier = rng.choice(["free", "pro", "enterprise"])
                d = dict(ts=t, service="checkout", level="info", msg="checkout finished", zone=z, version=v, tier=tier, duration_ms=rng.randint(5, 40))
                hit = {"zone": z == "us-east-1c", "version": v == "v2.14.0", "tier": tier == "enterprise", "none": rng.random() < 0.25, None: False}[cause]
                if hit and idx > 1500 and rng.random() < 0.8:
                    d.update(level="error", msg="payment provider returned an unexpected response")
                f.write(json.dumps(d) + "\n")

    cb = os.path.join(tmp, "common.base.ndjson")
    write_common(cb, b0, None, 1)
    for cause, expect in (("zone", "us-east-1c"), ("version", "v2.14.0"), ("tier", "enterprise"), ("none", "")):
        ci = os.path.join(tmp, f"common.{cause}.ndjson")
        write_common(ci, i0, cause, 2)
        _, rep = run_diff_json(bin_path, cb, ci)
        shares = [g.get("failing_lines_share", "") for g in rep["groups"] if g.get("failing_lines_share")]
        if expect and not any(expect in s for s in shares):
            errs.append(f"blind/common/{cause}: expected {expect} in failing_lines_share, got {shares}")
        if not expect and shares:
            errs.append(f"blind/common/none: expected no shared factor, got {shares}")

    # 9. Onset ordering beats earlier trickle of warnings
    ob = os.path.join(tmp, "onset.base.ndjson")
    oi = os.path.join(tmp, "onset.inc.ndjson")
    for p, start, inc in ((ob, b0, False), (oi, i0, True)):
        rng = random.Random(4 if inc else 3)
        rows = []
        for s in range(1800):
            t = start + dt.timedelta(seconds=s + rng.random() * 0.9)
            rows.append((t, {"ts": iso_ms(t), "service": "checkout", "level": "info", "msg": f"order placed id={rng.randint(1, 10**6)}"}))
            if s % 60 == 30:
                rows.append((t, {"ts": iso_ms(t), "service": "gateway", "level": "warn", "msg": f"upstream retry attempt={rng.randint(1, 3)}"}))
            if inc:
                if s >= 600 and s % 6 == 0:
                    rows.append((t, {"ts": iso_ms(t), "service": "payments", "level": "error", "msg": f"card processor rejected request code={rng.randint(1, 9)}"}))
                if s >= 1200:
                    for _ in range(2):
                        rows.append((t, {"ts": iso_ms(t), "service": "gateway", "level": "warn", "msg": f"upstream retry attempt={rng.randint(1, 3)}"}))
        rows.sort(key=lambda x: x[0])
        with open(p, "w", encoding="utf-8") as f:
            for _, obj in rows:
                f.write(json.dumps(obj) + "\n")
    _, rep = run_diff_json(bin_path, ob, oi)
    by_id = {g["id"]: g for g in rep["groups"]}
    first = by_id.get(rep["summary"]["first_changed_id"])
    if not first or first["service"] != "payments":
        errs.append(f"blind/onset: expected payments first, got {first and first['service']}")

    print(f"blind spots: {9 - len(errs)}/9 passed")
    return errs


class _Ev:
    __slots__ = ("t", "lvl", "svc", "kind", "p")

    def __init__(self, t, lvl, svc, kind, p):
        self.t, self.lvl, self.svc, self.kind, self.p = t, lvl, svc, kind, p


def _format_events(start: dt.datetime, incident: bool, seed: int) -> list[_Ev]:
    r = random.Random(seed)
    evs = []
    paths = ["/api/cart", "/api/checkout", "/api/products", "/healthz"]
    for i in range(600):
        t = start + dt.timedelta(seconds=i + r.random())
        evs.append(_Ev(t, "info", r.choice(["payments", "cart"]), "req", dict(
            path=r.choice(paths), ms=r.randint(3, 40), ip=f"10.4.{r.randint(0, 255)}.{r.randint(1, 254)}",
            rid=str(uuid.UUID(int=r.getrandbits(128))), size=r.randint(200, 9000), status=200,
        )))
    if incident:
        for i in range(60):
            t = start + dt.timedelta(seconds=300 + i * 4 + r.random())
            evs.append(_Ev(t, "error", "payments", "dberr", dict(
                ms=r.randint(2000, 5000), ip="10.0.7.12", rid=str(uuid.UUID(int=r.getrandbits(128))),
                status=500, path="/api/checkout", size=120,
            )))
    evs.sort(key=lambda e: e.t)
    return evs


def _text_msg(e: _Ev) -> str:
    if e.kind == "req":
        return f"request completed path={e.p['path']} duration={e.p['ms']}ms"
    return f"failed to acquire connection from pool: dial tcp {e.p['ip']}:5432: connect: connection refused"


def _build_formats() -> list[tuple[str, object, str, bool]]:
    d = lambda e, fmt: e.t.strftime(fmt)
    ms = lambda e: f"{e.t.microsecond // 1000:03d}"
    bad = lambda e: e.lvl == "error"

    def f_nginx_combined(e):
        return f'{e.p["ip"]} - - [{e.t.strftime("%d/%b/%Y:%H:%M:%S +0000")}] "GET {e.p["path"]} HTTP/1.1" {502 if e.kind == "dberr" else 200} {e.p["size"]} "-" "Mozilla/5.0" {e.p["ms"]/1000:.3f}'

    def f_postgres(e):
        if bad(e):
            body = "FATAL:  remaining connection slots are reserved"
        else:
            body = f"LOG:  duration: {e.p['ms']}.123 ms  statement: SELECT * FROM cart WHERE id = {random.randint(1, 99999)}"
        return f'{d(e, "%Y-%m-%d %H:%M:%S.")}{ms(e)} UTC [{random.randint(100, 999)}] {body}'

    def f_heroku(e):
        at_part = 'error code=H12 desc="Request timeout"' if bad(e) else "info"
        return f'{d(e, "%Y-%m-%dT%H:%M:%S+00:00")} heroku[router]: at={at_part} method=GET path="{e.p["path"]}" dyno=web.1 service={e.p["ms"]}ms status={503 if bad(e) else 200}'

    return [
        ("btfetch_loki_logfmt", lambda e: json.dumps({"ts": str(to_ns(e.t)), "labels": {"service_name": e.svc, "service": e.svc}, "line": f'ts={iso_ms(e.t)} caller=server.go:114 level={e.lvl} msg="{_text_msg(e)}" traceID={e.p["rid"][:16].replace("-","")}' }), "refused", True),
        ("btfetch_detected_level", lambda e: json.dumps({"ts": str(to_ns(e.t)), "labels": {"service_name": e.svc, "service": e.svc, "detected_level": e.lvl}, "line": _text_msg(e) if e.kind == "req" else f"pool exhausted for {e.p['ip']}:5432 after {e.p['ms']}ms"}), "exhausted", True),
        ("logcli_jsonl", lambda e: json.dumps({"labels": {"app": e.svc}, "line": json.dumps({"level": e.lvl, "msg": _text_msg(e), "request_id": e.p["rid"]}), "timestamp": iso_ms(e.t)}), "refused", True),
        ("logfmt", lambda e: f'ts={iso_ms(e.t)} level={e.lvl} service={e.svc} caller=server.go:114 msg="{_text_msg(e)}" request_id={e.p["rid"]}', "refused", True),
        ("logfmt_time", lambda e: f'time="{iso_ms(e.t)}" level={e.lvl} msg="{_text_msg(e)}" service={e.svc}', "refused", True),
        ("zap_json", lambda e: json.dumps({"level": e.lvl, "ts": round(e.t.timestamp(), 6), "caller": "pool/pool.go:88", "msg": _text_msg(e), "service": e.svc, "request_id": e.p["rid"]}), "refused", True),
        ("pino_json", lambda e: json.dumps({"level": {"info": 30, "error": 50}[e.lvl], "time": int(e.t.timestamp() * 1000), "pid": 17, "hostname": "payments-7d9c5b8f4d-x2x9z", "name": e.svc, "msg": _text_msg(e), "reqId": e.p["rid"]}), "refused", True),
        ("klog", lambda e: f'{"E" if bad(e) else "I"}{e.t.strftime("%m%d %H:%M:%S.%f")}       1 controller.go:114] {_text_msg(e)}', "refused", True),
        ("log4j", lambda e: f'{d(e,"%Y-%m-%d %H:%M:%S")},{ms(e)} {e.lvl.upper():5s} [http-nio-8080-exec-{random.randint(1,40)}] com.acme.{e.svc}.Handler - {_text_msg(e)}', "refused", True),
        ("springboot", lambda e: f'{d(e,"%Y-%m-%dT%H:%M:%S.")}{ms(e)}Z {e.lvl.upper():>5s} 1 --- [{e.svc}] [nio-8080-exec-{random.randint(1,9)}] c.a.p.Handler : {_text_msg(e)}', "refused", True),
        ("pylogging", lambda e: f'{d(e,"%Y-%m-%d %H:%M:%S")},{ms(e)} - {e.svc} - {e.lvl.upper()} - {_text_msg(e)}', "refused", True),
        ("syslog3164", lambda e: f'{d(e,"%b %d %H:%M:%S")} web-01 {e.svc}[{random.choice([812,813])}]: {e.lvl.upper()} {_text_msg(e)}', "refused", True),
        ("syslog5424", lambda e: f'<{131 if bad(e) else 134}>1 {iso_ms(e.t)} web-01 {e.svc} 812 - - {_text_msg(e)}', "refused", True),
        ("nginx_combined", f_nginx_combined, "502", True),
        ("nginx_error", lambda e: f_nginx_combined(e) if e.kind == "req" else f'{d(e,"%Y/%m/%d %H:%M:%S")} [error] 31#31: *{random.randint(1000,99999)} connect() failed (111: Connection refused) while connecting to upstream, client: {e.p["ip"]}', "refused", True),
        ("envoy_json", lambda e: json.dumps({"start_time": iso_ms(e.t), "method": "GET", "path": e.p["path"], "response_code": 503 if bad(e) else 200, "duration": e.p["ms"], "upstream_cluster": f"outbound|8080||{e.svc}.prod.svc.cluster.local"}), "503", True),
        ("traefik_json", lambda e: json.dumps({"DownstreamStatus": 502 if bad(e) else 200, "OriginStatus": 502 if bad(e) else 200, "RequestMethod": "GET", "RequestPath": e.p["path"], "ServiceName": f"prod-{e.svc}-8080@kubernetescrd", "level": "info", "msg": "", "time": iso_ms(e.t)}), "502", True),
        ("alb", lambda e: f'https {e.t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")} app/prod-alb/50dc6c495c0c9188 {e.p["ip"]}:2817 10.4.1.9:8080 0.001 {e.p["ms"]/1000:.3f} 0.000 {502 if bad(e) else 200} {"-" if bad(e) else 200} 34 {e.p["size"]} "GET https://shop.example.com:443{e.p["path"]} HTTP/1.1" "curl/7.46.0"', "502", True),
        ("docker_json", lambda e: json.dumps({"log": f"{e.lvl.upper()} {_text_msg(e)}\n", "stream": "stderr" if bad(e) else "stdout", "time": e.t.strftime("%Y-%m-%dT%H:%M:%S.%f000Z")}), "refused", True),
        ("firelens", lambda e: json.dumps({"container_id": "5f3c", "container_name": f"/ecs-prod-{e.svc}", "log": f"{e.lvl.upper()} {_text_msg(e)}", "source": "stdout"}), "refused", False),
        ("cloudwatch", lambda e: json.dumps({"logStreamName": f"ecs/{e.svc}/0f3e5e1c2b7a4e0d", "timestamp": int(e.t.timestamp() * 1000), "message": f"{e.lvl.upper()} {_text_msg(e)}", "eventId": str(random.getrandbits(180))}), "refused", True),
        ("kubectl_prefix", lambda e: f'[pod/{e.svc}-7d9c5b8f4d-x2x9z/{e.svc}] {e.t.strftime("%Y-%m-%dT%H:%M:%S.%f")}000Z {e.lvl.upper()} {_text_msg(e)}', "refused", True),
        ("cri", lambda e: f'{e.t.strftime("%Y-%m-%dT%H:%M:%S.%f")}000Z {"stderr" if bad(e) else "stdout"} F {e.lvl.upper()} {_text_msg(e)}', "refused", True),
        ("otlp_json", lambda e: json.dumps({"resourceLogs": [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": e.svc}}]}, "scopeLogs": [{"scope": {}, "logRecords": [{"timeUnixNano": str(to_ns(e.t)), "severityNumber": 17 if bad(e) else 9, "severityText": e.lvl.upper(), "body": {"stringValue": _text_msg(e)}, "attributes": []}]}]}]}), "refused", True),
        ("ecs_nested", lambda e: json.dumps({"@timestamp": iso_ms(e.t), "log": {"level": e.lvl}, "service": {"name": e.svc}, "message": _text_msg(e)}), "refused", True),
        ("gcp", lambda e: json.dumps({"insertId": e.p["rid"], "jsonPayload": {"message": _text_msg(e)}, "resource": {"type": "k8s_container", "labels": {"container_name": e.svc}}, "severity": e.lvl.upper(), "timestamp": iso_ms(e.t)}), "refused", True),
        ("serilog_clef", lambda e: json.dumps({**({"@t": iso_ms(e.t), "@m": _text_msg(e), "Application": e.svc}), **({"@l": "Error"} if bad(e) else {})}), "refused", True),
        ("structlog", lambda e: json.dumps({"event": _text_msg(e), "level": e.lvl, "timestamp": iso_ms(e.t), "service": e.svc}), "refused", True),
        ("postgres", f_postgres, "slots", True),
        ("go_std", lambda e: f'{d(e,"%Y/%m/%d %H:%M:%S")} {_text_msg(e)}', "refused", True),
        ("redis", lambda e: f'1:M {d(e,"%d %b %Y %H:%M:%S.")}{ms(e)} {"#" if bad(e) else "*"} {_text_msg(e)}', "refused", True),
        ("mongo_json", lambda e: json.dumps({"t": {"$date": iso_ms(e.t)}, "s": "E" if bad(e) else "I", "c": "NETWORK", "msg": _text_msg(e)}), "refused", True),
        ("mysql", lambda e: f'{d(e,"%Y-%m-%dT%H:%M:%S.%fZ")} 0 [{"ERROR" if bad(e) else "Note"}] [MY-010000] [Server] {_text_msg(e)}', "refused", True),
        ("haproxy", lambda e: f'{d(e,"%b %d %H:%M:%S")} lb haproxy[814]: {e.p["ip"]}:51234 [{d(e,"%d/%b/%Y:%H:%M:%S.")}{ms(e)}] fe_main bk_{e.svc}/srv1 0/0/1/{e.p["ms"]}/{e.p["ms"]+1} {503 if bad(e) else 200} {e.p["size"]} - - ---- 1/1/0/0/0 0/0 "GET {e.p["path"]} HTTP/1.1"', "503", True),
        ("elasticsearch", lambda e: f'[{d(e,"%Y-%m-%dT%H:%M:%S,")}{ms(e)}][{e.lvl.upper():5s}][o.e.{e.svc}.Pool] [node-1] {_text_msg(e)}', "refused", True),
        ("kafka", lambda e: f'[{d(e,"%Y-%m-%d %H:%M:%S,")}{ms(e)}] {e.lvl.upper()} {_text_msg(e)} (kafka.server.ReplicaManager)', "refused", True),
        ("rabbitmq", lambda e: f'{d(e,"%Y-%m-%d %H:%M:%S.%f+00:00")} [{e.lvl}] <0.{random.randint(100,999)}.0> {_text_msg(e)}', "refused", True),
        ("cassandra", lambda e: f'{e.lvl.upper():5s} [ReadStage-{random.randint(1,9)}] {d(e,"%Y-%m-%d %H:%M:%S,")}{ms(e)} StorageProxy.java:166 - {_text_msg(e)}', "refused", True),
        ("rails", lambda e: f'{e.lvl[0].upper()}, [{d(e,"%Y-%m-%dT%H:%M:%S.%f")} #1234] {e.lvl.upper():>5s} -- : {_text_msg(e)}', "refused", True),
        ("gunicorn", lambda e: f'[{d(e,"%Y-%m-%d %H:%M:%S +0000")}] [7] [{e.lvl.upper()}] {_text_msg(e)}', "refused", True),
        ("celery", lambda e: f'[{d(e,"%Y-%m-%d %H:%M:%S,")}{ms(e)}: {e.lvl.upper()}/MainProcess] {_text_msg(e)}', "refused", True),
        ("apache_err", lambda e: f'[{d(e,"%a %b %d %H:%M:%S.%f %Y")}] [proxy:{e.lvl}] [pid 1:tid 140] {_text_msg(e)}', "refused", True),
        ("coredns", lambda e: f'[{e.lvl.upper()}] plugin/{"errors" if bad(e) else "log"}: {_text_msg(e)}', "refused", False),
        ("fluentbit", lambda e: json.dumps({"@timestamp": iso_ms(e.t), "log": f"{e.lvl.upper()} {_text_msg(e)}", "kubernetes": {"pod_name": f"{e.svc}-7d9c5b8f4d-x2x9z", "container_name": e.svc}}), "refused", True),
        ("caddy", lambda e: json.dumps({"level": e.lvl, "ts": round(e.t.timestamp(), 6), "logger": "http.log.access", "msg": "handled request", "request": {"method": "GET", "uri": e.p["path"]}, "status": 502 if bad(e) else 200}), "502", True),
        ("loguru", lambda e: f'{d(e,"%Y-%m-%d %H:%M:%S.")}{ms(e)} | {e.lvl.upper():8s} | {e.svc}.pool:acquire:88 - {_text_msg(e)}', "refused", True),
        ("lambda_tabs", lambda e: f'{iso_ms(e.t)}\t{e.p["rid"]}\t{e.lvl.upper()}\t{_text_msg(e)}', "refused", True),
        ("heroku", f_heroku, "503", True),
        ("journal_iso", lambda e: f'{d(e,"%Y-%m-%dT%H:%M:%S+0000")} web-01 {e.svc}[812]: {e.lvl.upper()} {_text_msg(e)}', "refused", True),
    ]


def check_formats(bin_path: str, tmp: str) -> list[str]:
    errs: list[str] = []
    b0 = dt.datetime(2026, 12, 23, 13, 40, tzinfo=UTC)
    i0 = dt.datetime(2026, 12, 23, 14, 0, tzinfo=UTC)
    be = _format_events(b0, False, 1)
    ie = _format_events(i0, True, 2)
    fmts = _build_formats()
    ts_ok = lvl_ok = svc_ok = found_ok = refused = noisy = 0

    for name, fn, needle, has_time in fmts:
        random.seed(7)
        bp = os.path.join(tmp, f"fmt_{name}.base")
        ip = os.path.join(tmp, f"fmt_{name}.inc")
        with open(bp, "w", encoding="utf-8") as f:
            f.write("\n".join(fn(e) for e in be) + "\n")
        with open(ip, "w", encoding="utf-8") as f:
            f.write("\n".join(fn(e) for e in ie) + "\n")
        rc, rep = run_diff_json(bin_path, bp, ip, ["--top", "5000"])
        st = rep["summary"]["status"]
        if st == "unrecognized_format":
            refused += 1
        if not has_time and (st != "no_timestamps" or rc != 3):
            errs.append(f"format/{name}: expected status=no_timestamps exit=3, got status={st} exit={rc}")
        inc_stat = [x for x in rep["files"] if x["role"] == "incident"][0]
        if inc_stat["min_ts"]:
            ts_ok += 1
        elif has_time:
            errs.append(f"format/{name}: missed timestamp")
        if any("payments" in v["service"] for v in rep["service_volumes"]):
            svc_ok += 1
        changed = [g for g in rep["groups"] if g["bucket"] in ("new", "surged", "quiet", "shifted")]
        if needle in ("502", "503"):
            hits = [g for g in changed if needle in g["template"] or g["status_code"] == needle or needle in g.get("shift", "")]
        else:
            hits = [g for g in changed if needle in g["template"].lower() or needle in g["event"].lower() or needle in g["error_type"].lower()]
        if hits:
            found_ok += 1
        else:
            errs.append(f"format/{name}: missed injected failure ({needle})")
        if any(g["level"] in ("error", "fatal") for g in hits):
            lvl_ok += 1
        else:
            errs.append(f"format/{name}: missed error level")
        if len(changed) - len(hits) > 0:
            noisy += 1
            errs.append(f"format/{name}: {len(changed) - len(hits)} noise groups")

    n = len(fmts)
    print(f"formats ({n}): found={found_ok}/{n} time={ts_ok}/{n} level={lvl_ok}/{n} service={svc_ok}/{n} refused={refused} noisy={noisy}")
    if svc_ok < 24:
        errs.append(f"formats: service extraction regressed to {svc_ok}/49 (min 24)")
    return errs


def check_btfetch_stepback(bin_path: str, btfetch_path: str) -> list[str]:
    alert = int(dt.datetime(2026, 12, 23, 14, 5, tzinfo=UTC).timestamp())
    sec = 10**9
    clean_env = {k: v for k, v in os.environ.items() if not k.startswith(("BLOODTRAIL_", "LOKI_"))}

    def run_one(onset_min: int) -> str | None:
        onset = alert - 60 * onset_min
        log = []
        for t in range(alert - 86400 - 7200, alert + 3600):
            if abs(t - alert) > 7200 and abs(t - (alert - 86400)) > 7200:
                continue
            log.append((t * sec + 1, 'level=info msg="payment ok"'))
            if t >= onset:
                log.append((t * sec + 2, 'level=error msg="db pool exhausted"'))
            if t == onset:
                log.append((t * sec, 'level=warn msg="config reloaded, pool size 50 -> 5"'))
            if alert <= t < alert + 60:
                log.extend([(t * sec + 3, 'level=error msg="upstream reset"')] * 5)
        log.sort(key=lambda x: x[0])

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
                if u.path.endswith("/query"):
                    d = int(re.search(r"\[(\d+)s\]", q["query"]).group(1))
                    e = int(q["time"])
                    cnt = sum(1 for x in log if e - d * sec < x[0] <= e)
                    body = {"status": "success", "data": {"resultType": "vector", "result": [{"metric": {}, "value": [0, str(cnt)]}]}}
                else:
                    a, b, lim = int(q["start"]), int(q["end"]), int(q["limit"])
                    vals = [[str(x[0]), x[1]] for x in log if a <= x[0] < b][:lim]
                    body = {"status": "success", "data": {"resultType": "streams", "result": [{"stream": {"service_name": "payments"}, "values": vals}]}}
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                proc = subprocess.run(
                    [sys.executable, btfetch_path, "payments", "--at", "2026-12-23T14:05:00Z", "--bloodtrail-bin", bin_path],
                    capture_output=True, text=True,
                    env=dict(clean_env, LOKI_ADDR=f"http://127.0.0.1:{port}", TMPDIR=td),
                )
                if proc.returncode not in (0, 3):
                    return f"btfetch/{onset_min}m: exited {proc.returncode}: {proc.stderr[-200:]}"
                meta_p = re.search(r"^meta=(.*)$", proc.stdout, re.M).group(1)
                rec_p = re.search(r"^receipts=(.*)$", proc.stdout, re.M).group(1)
                meta = json.load(open(meta_p, encoding="utf-8"))
                rec = json.load(open(rec_p, encoding="utf-8"))
        finally:
            srv.shutdown()
            srv.server_close()

        parse_s = lambda s: int(dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
        a0, a1 = parse_s(meta["incident"]["start"]), parse_s(meta["incident"]["end"])
        want = (a1 - a0) + max(0, a1 - max(a0, onset)) + int(a0 <= onset < a1) + 5 * max(0, min(a1, alert + 60) - max(a0, alert))
        got = meta["incident"]["lines"]
        shown = any("config reloaded" in g["template"] and g["bucket"] != "stable" for g in rec["groups"])
        if got != want or not shown:
            return f"btfetch/{onset_min}m: kept {got}/{want} lines, trigger shown={shown}"
        return None

    with ThreadPoolExecutor(4) as ex:
        results = list(ex.map(run_one, (10, 20, 40, 70)))
    errs = [r for r in results if r]
    print(f"btfetch step-back: {4 - len(errs)}/4 passed")
    return errs


def check_digest_and_show(bin_path: str, tmp: str) -> list[str]:
    errs: list[str] = []
    bp = os.path.join(tmp, "dig.base.ndjson")
    ip = os.path.join(tmp, "dig.inc.ndjson")
    rp = os.path.join(tmp, "dig.receipts.json")
    with open(bp, "w", encoding="utf-8") as f:
        for i in range(60):
            f.write(json.dumps({"ts": f"2026-12-23T13:00:{i:02d}Z", "service": "api", "level": "info", "msg": "ok"}) + "\n")
    with open(ip, "w", encoding="utf-8") as f:
        for i in range(60):
            f.write(json.dumps({"ts": f"2026-12-23T14:00:{i:02d}Z", "service": "api", "level": "info", "msg": "ok"}) + "\n")
        f.write(json.dumps({"ts": "2026-12-23T14:00:18Z", "service": "api", "level": "warn", "msg": "pool size 50 -> 5"}) + "\n")
        for i in range(20, 35):
            f.write(json.dumps({"ts": f"2026-12-23T14:00:{i:02d}Z", "service": "api", "level": "error", "msg": "db pool exhausted"}) + "\n")

    rc, out, err = run_bt(bin_path, ["-f", "digest", "--receipts-out", rp, "-b", bp, "-i", ip])
    if rc != 0:
        errs.append(f"digest: exited {rc}: {err}")
    if len(out.encode()) > 4096:
        errs.append(f"digest: output too large ({len(out.encode())} bytes)")
    if "changed first (in order):" not in out or "db pool exhausted" not in out:
        errs.append("digest: missing changed first or failure line")
    if "pool size 50 -> 5" not in out:
        errs.append("digest: missing raw pre-onset line with numbers intact")

    rc_s, out_s, err_s = run_bt(bin_path, ["show", "--receipts", rp, "N1"])
    if rc_s != 0:
        errs.append(f"show: exited {rc_s}: {err_s}")
    else:
        item = json.loads(out_s)
        if item.get("id") != "N1":
            errs.append(f"show: expected id N1, got {item.get('id')}")

    # Identical healthy files must report no clear change
    rc_h, out_h, _ = run_bt(bin_path, ["-f", "digest", "-b", bp, "-i", bp])
    if rc_h != 0 or "no clear change" not in out_h:
        errs.append("digest/healthy: expected 'no clear change'")

    print(f"digest & show: {'ok' if not errs else f'{len(errs)} error(s)'}")
    return errs


def main() -> int:
    ap = argparse.ArgumentParser(description="Fast offline regression gate for bloodtrail")
    ap.add_argument("--bin", dest="bin_path", default=DEFAULT_BIN, help="Path to bloodtrail binary")
    ap.add_argument("--btfetch", default=DEFAULT_BTFETCH, help="Path to btfetch script")
    args = ap.parse_args()

    t0 = time.monotonic()
    errs: list[str] = []
    with tempfile.TemporaryDirectory(prefix="bloodtrail_gate_") as tmp:
        errs.extend(check_word_flips(args.bin_path, tmp))
        errs.extend(check_blind_spots(args.bin_path, tmp))
        errs.extend(check_formats(args.bin_path, tmp))
        errs.extend(check_btfetch_stepback(args.bin_path, args.btfetch))
        errs.extend(check_digest_and_show(args.bin_path, tmp))

    elapsed = time.monotonic() - t0
    if errs:
        sys.stderr.write(f"\nFAIL ({len(errs)} issue(s), {elapsed:.1f}s):\n")
        for e in errs:
            sys.stderr.write(f"  - {e}\n")
        return 1
    print(f"\nPASS: all regression gates passed in {elapsed:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
