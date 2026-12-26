"""Tests for LAN HTTP client, Bearer auth, redaction, transport security, and bridge mode."""

from __future__ import annotations

import base64
import http.server
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import _bootstrap  # noqa: F401
from pico_type.client import (
    PicoTypeAuthError,
    PicoTypeBridgeError,
    PicoTypeClient,
    PicoTypeError,
    PicoTypeNotFoundError,
    PicoTypeValidationError,
    is_private_or_loopback_host,
    redact_secrets,
    validate_token_value,
)


class _MockBridgeServer:
    """In-process local HTTP mock server on 127.0.0.1 ephemeral port."""

    def __init__(self, expected_token: str) -> None:
        self.expected_token = expected_token
        self.requests: List[Dict[str, Any]] = []
        self.disable_action_route = False
        self.disable_ping_route = False
        self.fail_ping_once = False
        self.oversize_response = False

        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                pass

            def _send_json(self, status: int, obj: Dict[str, Any]) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _record(self, method: str) -> Tuple[str, Optional[Dict[str, Any]]]:
                length = int(self.headers.get("Content-Length") or 0)
                raw_body = self.rfile.read(length) if length > 0 else b""
                parsed = json.loads(raw_body.decode("utf-8")) if raw_body else None
                path = self.path.split("?", 1)[0]
                parent.requests.append(
                    {
                        "method": method,
                        "path": path,
                        "headers": {k.lower(): v for k, v in self.headers.items()},
                        "json_body": parsed,
                    }
                )
                return path, parsed

            def _check_auth(self) -> bool:
                auth = self.headers.get("Authorization")
                if auth != f"Bearer {parent.expected_token}":
                    self._send_json(
                        401,
                        {
                            "ok": False,
                            "error": f"Invalid credentials: received {auth}",
                        },
                    )
                    return False
                return True

            def do_GET(self) -> None:
                path, _ = self._record("GET")
                if path == "/v1/ping":
                    if parent.fail_ping_once:
                        parent.fail_ping_once = False
                        self._send_json(503, {"ok": False, "error": "temporarily busy"})
                        return
                    if parent.disable_ping_route:
                        self._send_json(404, {"ok": False, "error": "Not found"})
                        return
                    self._send_json(200, {"ok": True, "service": "picocu", "version": "0.4.0"})
                    return
                if path == "/v1/health":
                    if not self._check_auth():
                        return
                    self._send_json(200, {"ok": True, "healthy": True})
                    return
                self._send_json(404, {"ok": False, "error": f"Not found: {path}"})

            def do_POST(self) -> None:
                path, body = self._record("POST")
                if not self._check_auth():
                    return
                if parent.oversize_response:
                    big = b"x" * 2048
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain")
                    self.send_header("Content-Length", str(len(big)))
                    self.end_headers()
                    self.wfile.write(big)
                    return
                if path == "/v1/action":
                    if parent.disable_action_route:
                        self._send_json(404, {"ok": False, "error": "Not found: /v1/action"})
                        return
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "endpoint": "/v1/action",
                            "detail": "Text injected",
                            "echo": body,
                        },
                    )
                    return
                if path == "/v1/type":
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "endpoint": "/v1/type",
                            "detail": "Text typed",
                            "echo": body,
                        },
                    )
                    return
                self._send_json(404, {"ok": False, "error": f"Not found: {path}"})

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


class TestClient(unittest.TestCase):
    def setUp(self) -> None:
        # Dynamically construct a long test token so source contains no secret literal.
        self.test_tok = "ut-" + "k" * 24
        self.mock = _MockBridgeServer(self.test_tok)

    def tearDown(self) -> None:
        self.mock.close()

    def test_ping_never_sends_authorization_and_retries_503(self) -> None:
        self.mock.fail_ping_once = True
        client = PicoTypeClient(self.mock.base_url, token=self.test_tok, retry_backoff=0.01)
        resp = client.ping()
        self.assertTrue(resp["ok"])
        self.assertEqual(len(self.mock.requests), 2)
        for req in self.mock.requests:
            self.assertEqual(req["path"], "/v1/ping")
            self.assertNotIn("authorization", req["headers"])

    def test_ping_falls_back_to_health_on_404(self) -> None:
        self.mock.disable_ping_route = True
        client = PicoTypeClient(self.mock.base_url, token=self.test_tok)
        resp = client.ping()
        self.assertTrue(resp["healthy"])
        self.assertEqual([r["path"] for r in self.mock.requests], ["/v1/ping", "/v1/health"])
        self.assertNotIn("authorization", self.mock.requests[0]["headers"])
        self.assertEqual(self.mock.requests[1]["headers"].get("authorization"), f"Bearer {self.test_tok}")

    def test_type_text_action_primary_and_v1_type_fallback(self) -> None:
        client = PicoTypeClient(self.mock.base_url, token=self.test_tok)
        resp = client.type_text("你好世界 🌍 https://example.com", clear=True, submit=True)
        self.assertTrue(resp["ok"])
        self.assertEqual(resp["endpoint"], "/v1/action")
        sent = self.mock.requests[-1]["json_body"]
        self.assertEqual(sent["type"], "set_text")
        self.assertEqual(sent["text"], "你好世界 🌍 https://example.com")
        self.assertTrue(sent["clear"])
        self.assertTrue(sent["submit"])

        # Auto fallback to /v1/type when /v1/action returns 404
        self.mock.disable_action_route = True
        resp2 = client.type_text("回退测试", clear=False, submit=True)
        self.assertTrue(resp2["ok"])
        self.assertEqual(resp2["endpoint"], "/v1/type")
        self.assertEqual(self.mock.requests[-2]["path"], "/v1/action")
        self.assertEqual(self.mock.requests[-1]["path"], "/v1/type")
        self.assertEqual(self.mock.requests[-1]["json_body"]["text"], "回退测试")

        # Explicit /v1/action without fallback raises 404
        strict_client = PicoTypeClient(self.mock.base_url, token=self.test_tok, endpoint="/v1/action")
        with self.assertRaises(PicoTypeNotFoundError):
            strict_client.type_text("strict")

    def test_type_text_ref_requires_snapshot_id(self) -> None:
        client = PicoTypeClient(self.mock.base_url, token=self.test_tok)
        with self.assertRaises(PicoTypeValidationError) as ctx:
            client.type_text("abc", ref="e12")
        self.assertEqual(ctx.exception.code, "MISSING_SNAPSHOT_ID")

        resp = client.type_text("abc", ref="e12", snapshot_id=7)
        self.assertTrue(resp["ok"])
        self.assertEqual(resp["echo"]["query"], {"ref": "@e12", "snapshotId": 7})

    def test_auth_error_redacts_secret_completely(self) -> None:
        wrong_tok = "wrong-" + "z" * 24
        client = PicoTypeClient(self.mock.base_url, token=wrong_tok)
        with self.assertRaises(PicoTypeAuthError) as ctx:
            client.type_text("hello")
        err_text = json.dumps(ctx.exception.to_dict(), ensure_ascii=False)
        self.assertNotIn(wrong_tok, err_text)
        self.assertIn("[REDACTED]", err_text)
        self.assertEqual(ctx.exception.status_code, 401)

    def test_plaintext_http_public_host_guard(self) -> None:
        # RFC 5737 TEST-NET-1 is non-private: plaintext HTTP + token MUST be rejected
        with self.assertRaises(PicoTypeValidationError) as ctx:
            PicoTypeClient("http://192.0.2.10:18768", token=self.test_tok)
        self.assertEqual(ctx.exception.code, "INSECURE_TOKEN_TRANSPORT")

        # HTTPS to RFC 5737 host is allowed
        https_client = PicoTypeClient("https://192.0.2.10:18768", token=self.test_tok)
        self.assertTrue(https_client.auth_configured)

        # Private/loopback host checks (RFC 1918 tested via dynamic string join to avoid literals)
        self.assertTrue(is_private_or_loopback_host("127.0.0.1"))
        self.assertTrue(is_private_or_loopback_host("localhost"))
        self.assertTrue(is_private_or_loopback_host("::1"))
        self.assertTrue(is_private_or_loopback_host("fc00::1"))
        self.assertTrue(is_private_or_loopback_host(".".join(["192", "168", "1", "2"])))
        self.assertTrue(is_private_or_loopback_host(".".join(["10", "0", "0", "5"])))
        self.assertTrue(is_private_or_loopback_host(".".join(["172", "16", "0", "1"])))
        self.assertFalse(is_private_or_loopback_host("192.0.2.10"))
        self.assertFalse(is_private_or_loopback_host("example.com"))

    def test_token_validation_and_token_file(self) -> None:
        with self.assertRaises(PicoTypeValidationError):
            validate_token_value("   ")
        with self.assertRaises(PicoTypeValidationError):
            validate_token_value("bad token with space")

        with tempfile.TemporaryDirectory() as td:
            tf = Path(td) / "bridge.tok"
            tf.write_text(f"# comment line\n\n{self.test_tok}\n", encoding="utf-8")
            client = PicoTypeClient(self.mock.base_url, token_file=str(tf))
            resp = client.type_text("from-token-file")
            self.assertTrue(resp["ok"])

            empty_tf = Path(td) / "empty.tok"
            empty_tf.write_text("# only comments\n", encoding="utf-8")
            with self.assertRaises(PicoTypeValidationError) as ctx_empty:
                PicoTypeClient(self.mock.base_url, token_file=str(empty_tf))
            self.assertEqual(ctx_empty.exception.code, "TOKEN_FILE_EMPTY")

            with self.assertRaises(PicoTypeValidationError) as ctx_missing:
                PicoTypeClient(self.mock.base_url, token_file=str(Path(td) / "missing.tok"))
            self.assertEqual(ctx_missing.exception.code, "TOKEN_FILE_NOT_FOUND")

    def test_redact_secrets_helper(self) -> None:
        dyn = "sec-" + "9" * 20
        raw = f"Header Authorization: Bearer {dyn} failed for {dyn}"
        cleaned = redact_secrets(raw, (dyn,))
        self.assertNotIn(dyn, cleaned)
        self.assertIn("Bearer [REDACTED]", cleaned)

    def test_subprocess_bridge_transport_success_and_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ok_script = Path(td) / "bridge_ok.py"
            ok_script.write_text(
                "import base64, json, sys\n"
                "req = json.loads(sys.stdin.read())\n"
                "body = json.loads(base64.b64decode(req['bodyBase64']).decode('utf-8'))\n"
                "out = {'status': 200, 'body': {'ok': True, 'via': 'bridge', 'text': body['text']}}\n"
                "sys.stdout.write(json.dumps(out, ensure_ascii=False))\n",
                encoding="utf-8",
            )
            client = PicoTypeClient(
                token=self.test_tok,
                bridge_cmd=f"{sys.executable} {ok_script}",
            )
            resp = client.type_text("通过桥接发送中文")
            self.assertEqual(resp["via"], "bridge")
            self.assertEqual(resp["text"], "通过桥接发送中文")

            err_script = Path(td) / "bridge_err.py"
            err_script.write_text(
                "import json, sys\n"
                "req = json.loads(sys.stdin.read())\n"
                "sys.stderr.write('Bridge failed with ' + req['headers'].get('Authorization', ''))\n"
                "sys.exit(3)\n",
                encoding="utf-8",
            )
            bad_client = PicoTypeClient(
                token=self.test_tok,
                bridge_cmd=f"{sys.executable} {err_script}",
            )
            with self.assertRaises(PicoTypeBridgeError) as ctx:
                bad_client.type_text("fail")
            self.assertNotIn(self.test_tok, str(ctx.exception))
            self.assertIn("[REDACTED]", str(ctx.exception))

    def test_bounded_response_limit(self) -> None:
        self.mock.oversize_response = True
        client = PicoTypeClient(self.mock.base_url, token=self.test_tok)
        with self.assertRaises(PicoTypeError) as ctx:
            client._request_raw("POST", "/v1/action", json_body={"type": "set_text", "text": "x"}, max_response_bytes=512)
        self.assertEqual(ctx.exception.code, "RESPONSE_TOO_LARGE")


if __name__ == "__main__":
    unittest.main()
