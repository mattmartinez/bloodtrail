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
        self.streams_by_call = []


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
                if state.count_override is not None:
                    cnt = state.count_override(q)
                else:
                    cnt = 10
                body = {"status": "success", "data": {"resultType": "vector", "result": [{"metric": {}, "value": [1, str(cnt)]}]}}
                self._send_json(body)
                return

            if parsed.path.endswith("/loki/api/v1/query_range"):
                start_ns = int(qs.get("start", ["0"])[0])
                end_ns = int(qs.get("end", ["0"])[0])
                query = qs.get("query", [""])[0]
                is_inc = start_ns >= int(dt.datetime(2026, 12, 23, 13, 55, tzinfo=dt.timezone.utc).timestamp() * 1_000_000_000)
                values = []
                if 'service_name="payments"' in query:
                    if is_inc:
                        values = [
                            [str(start_ns + 10_000_000_000), '{"level":"info","msg":"processed ok"}'],
                            [str(start_ns + 20_000_000_000), '{"level":"error","msg":"db pool exhausted"}'],
                            [str(start_ns + 25_000_000_000), '{"level":"error","msg":"db pool exhausted"}'],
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

    def test_grafana_proxy_fetches_equal_windows_and_never_leaks_token(self):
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
        self.assertIn("CHANGED FIRST", proc.stdout)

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
            self.assertEqual(len(meta["baselines"]), 2)
            with open(os.path.join(workdir, "receipts.json"), encoding="utf-8") as f:
                receipts = json.loads(f.read())
            self.assertEqual(receipts["summary"]["baseline_count"], 2)
            self.assertEqual(receipts["groups"][0]["service"], "payments")
            self.assertEqual(receipts["groups"][0]["inc_count"], 2)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

        proxy_paths = [p for p, _, _ in self.state.requests]
        self.assertTrue(all(p.startswith("/api/datasources/proxy/uid/loki-prod/loki/api/v1/") for p in proxy_paths))
        auth_headers = [h.get("Authorization") for _, _, h in self.state.requests]
        self.assertTrue(all(a == "Bearer glsa_secret_test_token" for a in auth_headers))

    def test_works_with_wasm_runner(self):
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
            self.assertEqual(meta["incident"]["start"], "2026-12-23T14:02:00Z")
            self.assertEqual(meta["incident"]["end"], "2026-12-23T14:17:00Z")
            yday = [b for b in meta["baselines"] if b["label"] == "yesterday"][0]
            self.assertEqual(yday["start"], "2026-12-22T14:02:00Z")
            self.assertEqual(yday["end"], "2026-12-22T14:17:00Z")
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
            self.assertEqual(meta["incident"]["start"], "2026-12-23T14:04:00Z")
            self.assertEqual(meta["incident"]["end"], "2026-12-23T14:09:00Z")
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
