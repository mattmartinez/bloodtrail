#!/usr/bin/env python3
"""Unit tests for btfetch using a local mock Loki / Grafana proxy HTTP server."""

import datetime as dt
import http.server
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
import urllib.parse

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BTFETCH_PATH = os.path.join(SCRIPT_DIR, "btfetch")
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(SCRIPT_DIR)))


def load_btfetch():
    loader = importlib.machinery.SourceFileLoader("btfetch_mod", BTFETCH_PATH)
    spec = importlib.util.spec_from_loader("btfetch_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class MockLokiState:
    def __init__(self):
        self.requests = []
        self.fail_code = 0
        self.count_override = None
        self.range_override = None


def make_handler(state: MockLokiState):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            state.requests.append((parsed.path, qs, dict(self.headers)))

            if state.fail_code:
                self.send_response(state.fail_code)
                self.end_headers()
                self.wfile.write(b"auth denied")
                return

            if parsed.path.endswith("/loki/api/v1/query"):
                q = qs.get("query", [""])[0]
                cnt = state.count_override(q) if state.count_override is not None else 10
                body = {"status": "success", "data": {"resultType": "vector", "result": [{"metric": {}, "value": [1, str(cnt)]}]}}
                self._send_json(body)
                return

            if parsed.path.endswith("/loki/api/v1/query_range"):
                start_ns = int(qs.get("start", ["0"])[0])
                end_ns = int(qs.get("end", ["0"])[0])
                limit = int(qs.get("limit", ["5000"])[0])
                query = qs.get("query", [""])[0]
                if state.range_override is not None:
                    self._send_json(state.range_override(query, start_ns, end_ns, limit))
                    return
                inc_floor = int(dt.datetime(2026, 12, 23, 13, 50, tzinfo=dt.timezone.utc).timestamp() * 1_000_000_000)
                is_inc = start_ns >= inc_floor
                values = []
                if 'service_name="payments"' in query:
                    if is_inc:
                        values = [
                            [str(start_ns + 10_000_000_000), '{"level":"info","msg":"processed ok"}'],
                            [str(start_ns + 600_000_000_000), '{"level":"error","msg":"db pool exhausted"}'],
                            [str(start_ns + 605_000_000_000), '{"level":"error","msg":"db pool exhausted"}'],
                            [str(start_ns + 610_000_000_000), '{"level":"error","msg":"db pool exhausted"}'],
                        ]
                    else:
                        values = [
                            [str(start_ns + 10_000_000_000), '{"level":"info","msg":"processed ok"}'],
                        ]
                body = {
                    "status": "success",
                    "data": {
                        "resultType": "streams",
                        "result": [{"stream": {"service_name": "payments"}, "values": values}] if values else [],
                    },
                }
                self._send_json(body)
                return

            self.send_response(404)
            self.end_headers()

        def _send_json(self, obj):
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    return Handler


class BtFetchTests(unittest.TestCase):
    def setUp(self):
        self.state = MockLokiState()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.state))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_grafana_proxy_fetches_contiguous_equal_windows_and_never_leaks_token(self):
        env = os.environ.copy()
        env["BLOODTRAIL_GRAFANA_URL"] = f"http://127.0.0.1:{self.port}"
        env["BLOODTRAIL_LOKI_UID"] = "loki-prod"
        env["BLOODTRAIL_GRAFANA_TOKEN"] = "glsa_secret_test_token"
        bin_path = os.path.join(REPO_ROOT, "bloodtrail")

        proc = subprocess.run(
            [
                sys.executable,
                BTFETCH_PATH,
                "payments",
                "--at",
                "2026-12-23T14:05:00Z",
                "--ns",
                "prod",
                "--bloodtrail-bin",
                bin_path,
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("db pool exhausted", proc.stdout)
        self.assertIn("changed first (in order):", proc.stdout)

        workdir = ""
        for ln in proc.stdout.splitlines():
            if ln.startswith("workdir="):
                workdir = ln.split("=", 1)[1]
        self.assertTrue(os.path.isdir(workdir))
        try:
            with open(os.path.join(workdir, "meta.json"), encoding="utf-8") as f:
                meta_txt = f.read()
            self.assertNotIn("glsa_secret_test_token", meta_txt)
            meta = json.loads(meta_txt)
            self.assertEqual(meta["window_secs"], 1800)
            self.assertEqual(meta["incident"]["start"], "2026-12-23T13:50:00Z")
            self.assertEqual(meta["incident"]["end"], "2026-12-23T14:20:00Z")
            self.assertEqual(len(meta["baselines"]), 2)
            pre = [b for b in meta["baselines"] if b["label"] == "pre_alert"][0]
            self.assertEqual(pre["end"], meta["incident"]["start"])
            with open(os.path.join(workdir, "receipts.json"), encoding="utf-8") as f:
                receipts = json.loads(f.read())
            self.assertEqual(receipts["summary"]["baseline_count"], 2)
            self.assertEqual(receipts["groups"][0]["service"], "payments")
            self.assertEqual(receipts["groups"][0]["inc_count"], 3)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

        proxy_paths = [p for p, _, _ in self.state.requests]
        self.assertTrue(all(p.startswith("/api/datasources/proxy/uid/loki-prod/loki/api/v1/") for p in proxy_paths))
        auth_headers = [h.get("Authorization") for _, _, h in self.state.requests]
        self.assertTrue(all(a == "Bearer glsa_secret_test_token" for a in auth_headers))

    def test_story_format_flag_emits_story_card(self):
        env = os.environ.copy()
        env["LOKI_ADDR"] = f"http://127.0.0.1:{self.port}"
        bin_path = os.path.join(REPO_ROOT, "bloodtrail")
        proc = subprocess.run(
            [
                sys.executable,
                BTFETCH_PATH,
                "payments",
                "--at",
                "2026-12-23T14:05:00Z",
                "--no-yesterday",
                "--format",
                "story",
                "--bloodtrail-bin",
                bin_path,
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("CHANGED FIRST", proc.stdout)
        self.assertIn("db pool exhausted", proc.stdout)
        workdir = [ln.split("=", 1)[1] for ln in proc.stdout.splitlines() if ln.startswith("workdir=")][0]
        shutil.rmtree(workdir, ignore_errors=True)

    def test_works_with_wasm_runner(self):
        wasm_bin = os.path.join(REPO_ROOT, "bloodtrail.wasm")
        main_src = os.path.join(REPO_ROOT, "main.blood")
        if not os.path.isfile(wasm_bin) or os.path.getmtime(wasm_bin) < os.path.getmtime(main_src):
            self.skipTest("bloodtrail.wasm is absent or older than main.blood")
        env = os.environ.copy()
        env["LOKI_ADDR"] = f"http://127.0.0.1:{self.port}"
        wasm_wrapper = os.path.join(REPO_ROOT, "bin", "bloodtrail-wasm")
        proc = subprocess.run(
            [
                sys.executable,
                BTFETCH_PATH,
                "payments",
                "--at",
                "2026-12-23T14:05:00Z",
                "--no-yesterday",
                "--bloodtrail-bin",
                wasm_wrapper,
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("db pool exhausted", proc.stdout)
        workdir = [ln.split("=", 1)[1] for ln in proc.stdout.splitlines() if ln.startswith("workdir=")][0]
        shutil.rmtree(workdir, ignore_errors=True)

    def test_preserves_repeated_timestamps_and_page_boundaries(self):
        mod = load_btfetch()
        old_limit = mod.BATCH_LIMIT
        mod.BATCH_LIMIT = 4
        try:
            t0 = 1_798_034_400_000_000_000
            rows = [
                (t0, "line-a"),
                (t0, "line-a"),
                (t0, "line-a"),
                (t0 + 10, "boundary-1"),
                (t0 + 10, "boundary-2"),
                (t0 + 20, "tail"),
            ]

            def serve(query, start_ns, end_ns, limit):
                picked = [[str(ts), msg] for ts, msg in rows if start_ns <= ts < end_ns][:limit]
                return {
                    "status": "success",
                    "data": {
                        "resultType": "streams",
                        "result": [{"stream": {"service_name": "payments"}, "values": picked}] if picked else [],
                    },
                }

            self.state.range_override = serve
            got = mod.fetch_window_records(
                f"http://127.0.0.1:{self.port}",
                {"Accept": "application/json"},
                ['{service_name="payments"}'],
                t0,
                t0 + 100,
                "service_name",
            )
            self.assertEqual([r[1]["line"] for r in got], [m for _, m in rows])
        finally:
            mod.BATCH_LIMIT = old_limit

    def test_steps_back_when_change_predates_window(self):
        alert_s = int(dt.datetime(2026, 12, 23, 14, 5, tzinfo=dt.timezone.utc).timestamp())
        onset_s = alert_s - 20 * 60
        sec = 1_000_000_000
        log = []
        for t in range(alert_s - 86400 - 3600, alert_s + 1800, 10):
            if abs(t - alert_s) > 5400 and abs(t - (alert_s - 86400)) > 5400:
                continue
            log.append((t * sec + 1, 'level=info msg="payment ok"'))
            if t >= onset_s:
                log.append((t * sec + 2, 'level=error msg="db pool exhausted"'))
            if t == onset_s:
                log.append((t * sec, 'level=warn msg="config reloaded, pool size 50 -> 5"'))

        def serve(query, start_ns, end_ns, limit):
            picked = [[str(ts), msg] for ts, msg in log if start_ns <= ts < end_ns][:limit]
            return {
                "status": "success",
                "data": {
                    "resultType": "streams",
                    "result": [{"stream": {"service_name": "payments"}, "values": picked}] if picked else [],
                },
            }

        self.state.range_override = serve
        env = os.environ.copy()
        env["LOKI_ADDR"] = f"http://127.0.0.1:{self.port}"
        bin_path = os.path.join(REPO_ROOT, "bloodtrail")
        proc = subprocess.run(
            [
                sys.executable,
                BTFETCH_PATH,
                "payments",
                "--at",
                "2026-12-23T14:05:00Z",
                "--skip-count-check",
                "--bloodtrail-bin",
                bin_path,
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("looking further back", proc.stderr)
        self.assertIn("config reloaded", proc.stdout)
        workdir = [ln.split("=", 1)[1] for ln in proc.stdout.splitlines() if ln.startswith("workdir=")][0]
        shutil.rmtree(workdir, ignore_errors=True)

    def test_shortens_window_when_line_count_exceeds_max(self):
        self.state.count_override = lambda q: 300000 if "[1800s]" in q else 5000
        env = os.environ.copy()
        env["LOKI_ADDR"] = f"http://127.0.0.1:{self.port}"
        bin_path = os.path.join(REPO_ROOT, "bloodtrail")

        proc = subprocess.run(
            [
                sys.executable,
                BTFETCH_PATH,
                "payments",
                "--at",
                "2026-12-23T14:05:00Z",
                "--bloodtrail-bin",
                bin_path,
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 3, proc.stderr)
        self.assertIn("partial_window", proc.stderr)
        workdir = [ln.split("=", 1)[1] for ln in proc.stdout.splitlines() if ln.startswith("workdir=")][0]
        try:
            with open(os.path.join(workdir, "meta.json"), encoding="utf-8") as f:
                meta = json.loads(f.read())
            self.assertEqual(meta["window_secs"], 900)
            self.assertTrue(meta["partial_window"])
            self.assertEqual(meta["incident"]["start"], "2026-12-23T13:57:30Z")
            self.assertEqual(meta["incident"]["end"], "2026-12-23T14:12:30Z")
            yday = [b for b in meta["baselines"] if b["label"] == "yesterday"][0]
            self.assertEqual(yday["start"], "2026-12-22T13:57:30Z")
            self.assertEqual(yday["end"], "2026-12-22T14:12:30Z")
            with open(os.path.join(workdir, "receipts.json"), encoding="utf-8") as f:
                receipts = json.loads(f.read())
            self.assertEqual(receipts["summary"]["status"], "partial_window")
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def test_min_window_shortening_still_covers_post_alert_minutes(self):
        self.state.count_override = lambda q: 500000
        env = os.environ.copy()
        env["LOKI_ADDR"] = f"http://127.0.0.1:{self.port}"
        bin_path = os.path.join(REPO_ROOT, "bloodtrail")

        proc = subprocess.run(
            [
                sys.executable,
                BTFETCH_PATH,
                "payments",
                "--at",
                "2026-12-23T14:05:00Z",
                "--no-yesterday",
                "--bloodtrail-bin",
                bin_path,
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 3, proc.stderr)
        workdir = [ln.split("=", 1)[1] for ln in proc.stdout.splitlines() if ln.startswith("workdir=")][0]
        try:
            with open(os.path.join(workdir, "meta.json"), encoding="utf-8") as f:
                meta = json.loads(f.read())
            self.assertEqual(meta["window_secs"], 300)
            self.assertEqual(meta["incident"]["start"], "2026-12-23T14:02:30Z")
            self.assertEqual(meta["incident"]["end"], "2026-12-23T14:07:30Z")
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def test_hyphenated_service_with_ns_builds_valid_logql(self):
        mod = load_btfetch()
        queries = mod.build_queries("prod-datafaucet", "service_name", "prod", "namespace", ["api.v2"])
        excl_q = queries[-1]
        self.assertIn('service_name!~"prod-datafaucet|api\\\\.v2"', excl_q)
        self.assertNotIn("\\-", excl_q)

    def test_empty_loki_windows_propagate_no_data_nonzero(self):
        env = os.environ.copy()
        env["LOKI_ADDR"] = f"http://127.0.0.1:{self.port}"
        bin_path = os.path.join(REPO_ROOT, "bloodtrail")
        proc = subprocess.run(
            [
                sys.executable,
                BTFETCH_PATH,
                "missing-service",
                "--at",
                "2026-12-23T14:05:00Z",
                "--no-yesterday",
                "--bloodtrail-bin",
                bin_path,
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 3, proc.stderr)
        workdir = [ln.split("=", 1)[1] for ln in proc.stdout.splitlines() if ln.startswith("workdir=")][0]
        try:
            with open(os.path.join(workdir, "receipts.json"), encoding="utf-8") as f:
                receipts = json.loads(f.read())
            self.assertEqual(receipts["summary"]["status"], "no_data")
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def test_http_error_fails_nonzero(self):
        self.state.fail_code = 401
        env = os.environ.copy()
        env["LOKI_ADDR"] = f"http://127.0.0.1:{self.port}"
        proc = subprocess.run(
            [sys.executable, BTFETCH_PATH, "payments", "--at", "2026-12-23T14:05:00Z"],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("HTTP 401", proc.stderr)


if __name__ == "__main__":
    unittest.main()
