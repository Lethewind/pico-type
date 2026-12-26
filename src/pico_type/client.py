"""Zero-dependency HTTP/HTTPS and pluggable bridge client for PicoCU / pico-type."""

from __future__ import annotations

import base64
import http.client
import ipaddress
import json
import math
import os
import re
import shlex
import socket
import ssl
import subprocess
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from .config import DEFAULT_PICOCU_URL, DEFAULT_TIMEOUT_SEC

DEFAULT_RETRIES = 2
DEFAULT_RETRY_BACKOFF_SEC = 0.25
DEFAULT_MAX_RESPONSE_BYTES = 4 * 1024 * 1024  # 4 MiB
READ_CHUNK_SIZE = 64 * 1024

_BEARER_RE = re.compile(r"(?i)(Bearer\s+)(?!\[REDACTED\])([^\s\"',;\]}]+)")
_VALID_ENDPOINTS = ("auto", "/v1/action", "/v1/type")


def redact_secrets(text: str, secrets: Iterable[Optional[str]] = ()) -> str:
    """Scrub configured tokens and Bearer credentials from error or log text."""
    if not text:
        return text
    out = _BEARER_RE.sub(r"\1[REDACTED]", text)
    for secret in secrets:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "[REDACTED]")
    return out


def validate_token_value(token: str) -> str:
    """Validate Bearer token value and reject whitespace or control characters."""
    if not isinstance(token, str):
        raise PicoTypeValidationError("Bearer token must be a string", code="INVALID_TOKEN")
    stripped = token.strip()
    if not stripped:
        raise PicoTypeValidationError("Bearer token must not be empty", code="INVALID_TOKEN")
    for ch in stripped:
        code = ord(ch)
        if code < 0x20 or code == 0x7F or ch.isspace():
            raise PicoTypeValidationError(
                "Bearer token contains forbidden whitespace or control characters",
                code="INVALID_TOKEN",
            )
    return stripped


def is_private_or_loopback_host(host: Optional[str]) -> bool:
    """Return True only for localhost, loopback, RFC1918 LAN, or IPv6 ULA/link-local literals."""
    if not host:
        return False
    h = host.strip().lower()
    if h.startswith("[") and h.endswith("]"):
        h = h[1:-1]
    if h == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    if ip.is_loopback or ip.is_link_local:
        return True
    if isinstance(ip, ipaddress.IPv4Address):
        b0, b1, _, _ = ip.packed
        return (
            b0 == 127
            or b0 == 10
            or (b0 == 172 and 16 <= b1 <= 31)
            or (b0 == 192 and b1 == 168)
        )
    return (ip.packed[0] & 0xFE) == 0xFC


def _read_token_from_file(file_path: str) -> str:
    p = Path(file_path.strip()).expanduser()
    if not p.is_file():
        raise PicoTypeValidationError(
            f"Token file not found: {p}",
            code="TOKEN_FILE_NOT_FOUND",
        )
    try:
        content = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise PicoTypeValidationError(
            f"Unable to read token file '{p}': {exc.strerror or exc}",
            code="TOKEN_FILE_READ_ERROR",
        ) from None
    for line in content.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return validate_token_value(stripped)
    raise PicoTypeValidationError(
        f"Token file is empty: {p}",
        code="TOKEN_FILE_EMPTY",
    )


def resolve_token(
    token: Optional[str] = None,
    token_file: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
) -> Optional[str]:
    """Resolve Bearer token with precedence:
    1. Explicit ``token`` argument
    2. Explicit ``token_file`` argument
    3. ``PICO_TYPE_TOKEN`` / ``PICOCU_TOKEN`` environment variable
    4. ``PICO_TYPE_TOKEN_FILE`` / ``PICOCU_TOKEN_FILE`` environment variable
    """
    environ = env if env is not None else os.environ

    if token is not None and token.strip():
        return validate_token_value(token)

    if token_file is not None and token_file.strip():
        return _read_token_from_file(token_file)

    for key in ("PICO_TYPE_TOKEN", "PICOCU_TOKEN"):
        env_token = environ.get(key)
        if env_token and env_token.strip():
            return validate_token_value(env_token)

    for key in ("PICO_TYPE_TOKEN_FILE", "PICOCU_TOKEN_FILE"):
        env_file = environ.get(key)
        if env_file and env_file.strip():
            return _read_token_from_file(env_file)

    return None


class PicoTypeError(RuntimeError):
    """Structured, secret-redacted error raised by pico-type."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "PICO_TYPE_ERROR",
        status_code: Optional[int] = None,
        detail: Optional[str] = None,
        hint: Optional[str] = None,
        retryable: bool = False,
        secrets: Iterable[Optional[str]] = (),
    ) -> None:
        clean_msg = redact_secrets(message, secrets)
        clean_detail = redact_secrets(detail, secrets) if detail else None
        clean_hint = redact_secrets(hint, secrets) if hint else None
        super().__init__(clean_msg)
        self.code = code
        self.status_code = status_code
        self.detail = clean_detail
        self.hint = clean_hint
        self.retryable = retryable

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "ok": False,
            "code": self.code,
            "error": str(self),
        }
        if self.status_code is not None:
            data["statusCode"] = self.status_code
        if self.detail:
            data["detail"] = self.detail
        if self.hint:
            data["hint"] = self.hint
        return data


class PicoTypeAuthError(PicoTypeError):
    pass


class PicoTypeNotFoundError(PicoTypeError):
    pass


class PicoTypeTimeoutError(PicoTypeError):
    pass


class PicoTypeConnectionError(PicoTypeError):
    pass


class PicoTypeServerError(PicoTypeError):
    pass


class PicoTypeValidationError(PicoTypeError):
    pass


class PicoTypeBridgeError(PicoTypeError):
    pass


@dataclass
class HttpResult:
    status: int
    headers: Dict[str, str]
    body: bytes


def _build_full_path(base_path: str, path: str, query: Optional[Dict[str, Any]]) -> str:
    clean_base = base_path.rstrip("/")
    clean_path = "/" + path.lstrip("/")
    full = clean_base + clean_path
    if query:
        items: List[Tuple[str, str]] = []
        for k, v in query.items():
            if v is None:
                continue
            if isinstance(v, bool):
                items.append((k, "true" if v else "false"))
            else:
                items.append((k, str(v)))
        if items:
            full += "?" + urllib.parse.urlencode(items)
    return full


def _read_bounded_response(
    resp: http.client.HTTPResponse,
    max_bytes: int,
    secrets: Iterable[Optional[str]],
) -> bytes:
    """Read HTTP response body up to ``max_bytes`` to prevent unbounded memory consumption."""
    cl_raw = resp.getheader("Content-Length")
    if cl_raw is not None:
        try:
            if int(cl_raw.strip()) > max_bytes:
                raise PicoTypeError(
                    f"Response body ({cl_raw.strip()} bytes) exceeds maximum allowed {max_bytes} bytes",
                    code="RESPONSE_TOO_LARGE",
                    secrets=secrets,
                )
        except ValueError:
            pass

    chunks: List[bytes] = []
    total = 0
    while True:
        chunk = resp.read(READ_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise PicoTypeError(
                f"Response body exceeds maximum allowed {max_bytes} bytes",
                code="RESPONSE_TOO_LARGE",
                secrets=secrets,
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _parse_positive_float(raw: Any, name: str) -> float:
    if isinstance(raw, bool):
        raise PicoTypeValidationError(f"Invalid {name}: boolean is not allowed", code="INVALID_CONFIG")
    try:
        val = float(raw)
    except (TypeError, ValueError):
        raise PicoTypeValidationError(f"Invalid {name}: expected a positive number", code="INVALID_CONFIG") from None
    if not math.isfinite(val) or val <= 0:
        raise PicoTypeValidationError(f"Invalid {name}: must be a finite number > 0", code="INVALID_CONFIG")
    return val


def _parse_non_negative_float(raw: Any, name: str) -> float:
    if isinstance(raw, bool):
        raise PicoTypeValidationError(f"Invalid {name}: boolean is not allowed", code="INVALID_CONFIG")
    try:
        val = float(raw)
    except (TypeError, ValueError):
        raise PicoTypeValidationError(
            f"Invalid {name}: expected a non-negative number", code="INVALID_CONFIG"
        ) from None
    if not math.isfinite(val) or val < 0:
        raise PicoTypeValidationError(f"Invalid {name}: must be a finite number >= 0", code="INVALID_CONFIG")
    return val


def _parse_non_negative_int(raw: Any, name: str) -> int:
    if isinstance(raw, bool):
        raise PicoTypeValidationError(f"Invalid {name}: boolean is not allowed", code="INVALID_CONFIG")
    try:
        val = int(raw)
    except (TypeError, ValueError):
        raise PicoTypeValidationError(
            f"Invalid {name}: expected a non-negative integer", code="INVALID_CONFIG"
        ) from None
    if val < 0:
        raise PicoTypeValidationError(f"Invalid {name}: must be >= 0", code="INVALID_CONFIG")
    return val


def _normalize_ref(ref: str) -> str:
    s = str(ref).strip()
    return s if s.startswith("@") else f"@{s}"


class DirectHttpTransport:
    """Pure stdlib HTTP/HTTPS transport."""

    def __init__(self, base_url: str, *, insecure_tls: bool = False) -> None:
        try:
            parsed = urllib.parse.urlparse(base_url.strip())
            port = parsed.port
        except ValueError as exc:
            raise PicoTypeValidationError(f"Invalid PICOCU_URL: {exc}", code="INVALID_URL") from None
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise PicoTypeValidationError(
                f"Invalid PICOCU_URL (must be http:// or https://): {base_url}",
                code="INVALID_URL",
            )
        self.scheme = parsed.scheme
        self.host = parsed.hostname
        self.port = port or (443 if self.scheme == "https" else 80)
        self.base_path = parsed.path.rstrip("/")
        host_fmt = f"[{self.host}]" if ":" in self.host else self.host
        self.base_url = f"{self.scheme}://{host_fmt}:{self.port}{self.base_path}"
        self.insecure_tls = insecure_tls

    def _open_connection(self, timeout: float) -> http.client.HTTPConnection:
        if self.scheme == "https":
            ctx = ssl._create_unverified_context() if self.insecure_tls else ssl.create_default_context()
            return http.client.HTTPSConnection(self.host, self.port, timeout=timeout, context=ctx)
        return http.client.HTTPConnection(self.host, self.port, timeout=timeout)

    def request(
        self,
        method: str,
        path: str,
        *,
        query: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        body: Optional[bytes] = None,
        timeout: float = DEFAULT_TIMEOUT_SEC,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        secrets: Iterable[Optional[str]] = (),
    ) -> HttpResult:
        full_path = _build_full_path(self.base_path, path, query)
        req_headers = dict(headers or {})
        if body is not None:
            req_headers.setdefault("Content-Length", str(len(body)))
        conn = self._open_connection(timeout)
        try:
            conn.request(method, full_path, body=body, headers=req_headers)
            resp = conn.getresponse()
            resp_body = _read_bounded_response(resp, max_response_bytes, secrets)
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return HttpResult(status=resp.status, headers=resp_headers, body=resp_body)
        except PicoTypeError:
            raise
        except socket.timeout as exc:
            raise PicoTypeTimeoutError(
                f"Request timed out after {timeout:.1f}s: {method} {path}",
                code="TIMEOUT",
                detail=str(exc),
                retryable=True,
                secrets=secrets,
            ) from None
        except (OSError, http.client.HTTPException) as exc:
            raise PicoTypeConnectionError(
                f"Failed to connect to bridge at {self.base_url} ({method} {path}): {exc}",
                code="CONNECTION_ERROR",
                detail=str(exc),
                hint="Ensure PicoCU is running on the headset and reachable on LAN, or pass --adb for USB fallback.",
                retryable=True,
                secrets=secrets,
            ) from None
        finally:
            try:
                conn.close()
            except Exception:
                pass


class SubprocessBridgeTransport:
    """Pluggable transport invoking an external bridge command via JSON stdin/stdout.

    Protocol:
      stdin JSON:  {"method", "path", "query", "headers", "bodyBase64", "timeout"}
      stdout JSON: {"status": int, "headers": {...}, "bodyBase64": "..."} (or "body": str|dict)
    """

    def __init__(self, bridge_cmd: str) -> None:
        try:
            argv = shlex.split(bridge_cmd.strip())
        except ValueError as exc:
            raise PicoTypeValidationError(
                f"Invalid bridge command syntax: {exc}",
                code="INVALID_BRIDGE_CMD",
            ) from None
        if not argv:
            raise PicoTypeValidationError("Bridge command must not be empty", code="INVALID_BRIDGE_CMD")
        self.argv = argv

    def request(
        self,
        method: str,
        path: str,
        *,
        query: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        body: Optional[bytes] = None,
        timeout: float = DEFAULT_TIMEOUT_SEC,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        secrets: Iterable[Optional[str]] = (),
    ) -> HttpResult:
        envelope: Dict[str, Any] = {
            "method": method,
            "path": path,
            "query": {k: v for k, v in (query or {}).items() if v is not None},
            "headers": dict(headers or {}),
            "bodyBase64": base64.b64encode(body).decode("ascii") if body is not None else None,
            "timeout": timeout,
        }
        payload = json.dumps(envelope, ensure_ascii=False).encode("utf-8")
        try:
            proc = subprocess.run(
                self.argv,
                input=payload,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=max(5.0, timeout + 5.0),
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise PicoTypeTimeoutError(
                f"Bridge command timed out after {timeout:.1f}s: {method} {path}",
                code="BRIDGE_TIMEOUT",
                retryable=True,
                secrets=secrets,
            ) from None
        except OSError as exc:
            raise PicoTypeBridgeError(
                f"Failed to start bridge command ({Path(self.argv[0]).name}): {exc.strerror or type(exc).__name__}",
                code="BRIDGE_EXEC_ERROR",
                retryable=False,
                secrets=secrets,
            ) from None

        stdout_text = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
        stderr_text = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        if proc.returncode != 0:
            raise PicoTypeBridgeError(
                f"Bridge command exited with code {proc.returncode}: {stderr_text or stdout_text}",
                code="BRIDGE_ERROR",
                detail=stderr_text or stdout_text,
                retryable=False,
                secrets=secrets,
            )

        try:
            resp_obj = json.loads(stdout_text)
        except Exception as exc:
            raise PicoTypeBridgeError(
                f"Bridge command returned invalid JSON: {exc}",
                code="BRIDGE_INVALID_RESPONSE",
                detail=stdout_text[:300],
                retryable=False,
                secrets=secrets,
            ) from None

        if not isinstance(resp_obj, dict) or "status" not in resp_obj:
            raise PicoTypeBridgeError(
                "Bridge response must be a JSON object containing 'status'",
                code="BRIDGE_INVALID_RESPONSE",
                secrets=secrets,
            )

        status = int(resp_obj["status"])
        raw_headers = resp_obj.get("headers") or {}
        resp_headers = {str(k).lower(): str(v) for k, v in raw_headers.items()}
        if resp_obj.get("bodyBase64") is not None:
            resp_body = base64.b64decode(resp_obj["bodyBase64"])
        elif resp_obj.get("body") is not None:
            body_val = resp_obj["body"]
            if isinstance(body_val, (dict, list)):
                resp_body = json.dumps(body_val, ensure_ascii=False).encode("utf-8")
            else:
                resp_body = str(body_val).encode("utf-8")
        else:
            resp_body = b""

        if len(resp_body) > max_response_bytes:
            raise PicoTypeError(
                f"Bridge response body ({len(resp_body)} bytes) exceeds maximum allowed {max_response_bytes} bytes",
                code="RESPONSE_TOO_LARGE",
                secrets=secrets,
            )
        return HttpResult(status=status, headers=resp_headers, body=resp_body)


class PicoTypeClient:
    """High-level LAN HTTP & pluggable bridge client for pico-type.

    Talks to PicoCU's on-device HTTP server (``POST /v1/action`` with
    ``type="set_text"`` and unauthenticated ``GET /v1/ping``), and also supports
    lightweight ``POST /v1/type`` bridges via automatic 404 fallback or explicit
    ``endpoint="/v1/type"``.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        *,
        token: Optional[str] = None,
        token_file: Optional[str] = None,
        bridge_cmd: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        retry_backoff: float = DEFAULT_RETRY_BACKOFF_SEC,
        insecure_tls: bool = False,
        endpoint: str = "auto",
        env: Optional[Mapping[str, str]] = None,
    ) -> None:
        environ = env if env is not None else os.environ
        self._token = resolve_token(token=token, token_file=token_file, env=environ)
        resolved_bridge = (
            bridge_cmd
            if bridge_cmd is not None
            else (environ.get("PICO_TYPE_BRIDGE_CMD") or environ.get("PICOCU_BRIDGE_CMD"))
        )
        self._bridge_cmd = resolved_bridge.strip() if resolved_bridge and resolved_bridge.strip() else None
        self.base_url = (
            base_url
            or environ.get("PICO_TYPE_URL")
            or environ.get("PICOCU_URL")
            or DEFAULT_PICOCU_URL
        ).strip()

        if endpoint not in _VALID_ENDPOINTS:
            raise PicoTypeValidationError(
                f"Invalid endpoint {endpoint!r}; expected one of {', '.join(_VALID_ENDPOINTS)}",
                code="INVALID_CONFIG",
            )
        self.endpoint = endpoint

        if timeout is not None:
            self.timeout = _parse_positive_float(timeout, "timeout")
        else:
            env_to = environ.get("PICO_TYPE_TIMEOUT") or environ.get("PICOCU_TIMEOUT")
            self.timeout = (
                _parse_positive_float(env_to, "timeout")
                if (env_to is not None and env_to.strip())
                else DEFAULT_TIMEOUT_SEC
            )

        if max_retries is not None:
            self.max_retries = _parse_non_negative_int(max_retries, "max_retries")
        else:
            env_ret = environ.get("PICO_TYPE_RETRIES") or environ.get("PICOCU_RETRIES")
            self.max_retries = (
                _parse_non_negative_int(env_ret, "retries")
                if (env_ret is not None and env_ret.strip())
                else DEFAULT_RETRIES
            )

        self.retry_backoff = _parse_non_negative_float(retry_backoff, "retry_backoff")

        if self._bridge_cmd:
            self._transport: Any = SubprocessBridgeTransport(self._bridge_cmd)
        else:
            transport = DirectHttpTransport(self.base_url, insecure_tls=insecure_tls)
            if self._token and transport.scheme == "http" and not is_private_or_loopback_host(transport.host):
                raise PicoTypeValidationError(
                    "Refusing to send Bearer token over plaintext HTTP to a non-private host; use HTTPS instead",
                    code="INSECURE_TOKEN_TRANSPORT",
                )
            self._transport = transport

    def __repr__(self) -> str:
        mode = "bridge" if self._bridge_cmd else "http"
        return f"PicoTypeClient(mode={mode!r}, base_url={self.base_url!r}, auth_configured={bool(self._token)})"

    @property
    def auth_configured(self) -> bool:
        return bool(self._token)

    def _secrets(self) -> Tuple[Optional[str], ...]:
        return (self._token,) if self._token else ()

    def _build_headers(
        self,
        *,
        include_auth: bool = True,
        extra: Optional[Dict[str, str]] = None,
    ) -> Dict[str, str]:
        headers: Dict[str, str] = {"User-Agent": "pico-type/0.1.0"}
        if include_auth and self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        if extra:
            headers.update(extra)
        return headers

    def _request_raw(
        self,
        method: str,
        path: str,
        *,
        query: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        extra_headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        idempotent: Optional[bool] = None,
        include_auth: bool = True,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    ) -> HttpResult:
        req_timeout = self.timeout if timeout is None else _parse_positive_float(timeout, "timeout")
        # Hard guardrail: never attach Authorization header to unauthenticated /v1/ping probe
        clean_path = "/" + path.lstrip("/")
        eff_auth = False if (method.upper() == "GET" and clean_path == "/v1/ping") else include_auth
        headers = self._build_headers(include_auth=eff_auth, extra=extra_headers)
        body_bytes: Optional[bytes] = None
        if json_body is not None:
            body_bytes = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            headers.setdefault("Content-Type", "application/json; charset=utf-8")

        can_retry = (method.upper() == "GET") if idempotent is None else bool(idempotent)
        attempts = (self.max_retries + 1) if can_retry else 1
        last_exc: Optional[Exception] = None

        for attempt in range(attempts):
            try:
                res = self._transport.request(
                    method.upper(),
                    clean_path,
                    query=query,
                    headers=headers,
                    body=body_bytes,
                    timeout=req_timeout,
                    max_response_bytes=max_response_bytes,
                    secrets=self._secrets(),
                )
                if can_retry and res.status in (502, 503, 504) and attempt + 1 < attempts:
                    time.sleep(self.retry_backoff * (attempt + 1))
                    continue
                return res
            except PicoTypeError as exc:
                last_exc = exc
                if can_retry and exc.retryable and attempt + 1 < attempts:
                    time.sleep(self.retry_backoff * (attempt + 1))
                    continue
                raise

        assert last_exc is not None
        raise last_exc

    def _decode_json_body(self, body: bytes) -> Optional[Dict[str, Any]]:
        if not body:
            return None
        try:
            obj = json.loads(body.decode("utf-8"))
            if isinstance(obj, dict):
                return obj
            return {"data": obj}
        except Exception:
            return None

    def _raise_for_status(self, res: HttpResult, method: str, path: str) -> None:
        if 200 <= res.status < 300:
            return

        secrets = self._secrets()
        parsed = self._decode_json_body(res.body)
        raw_err = ""
        server_error_code: Optional[str] = None
        if parsed:
            raw_err = str(parsed.get("error") or parsed.get("detail") or parsed.get("message") or "")
            if parsed.get("errorCode"):
                server_error_code = str(parsed["errorCode"])
        if not raw_err and res.body:
            raw_err = res.body.decode("utf-8", errors="replace").strip()[:400]
        raw_err = redact_secrets(raw_err, secrets)

        if res.status == 401:
            raise PicoTypeAuthError(
                raw_err or f"Unauthorized ({method} {path}): check --token-file / PICOCU_TOKEN",
                code=server_error_code or "UNAUTHORIZED",
                status_code=401,
                detail=raw_err,
                secrets=secrets,
            )
        if res.status == 403:
            raise PicoTypeAuthError(
                raw_err or f"Forbidden ({method} {path})",
                code=server_error_code or "FORBIDDEN",
                status_code=403,
                detail=raw_err,
                secrets=secrets,
            )
        if res.status == 404:
            raise PicoTypeNotFoundError(
                raw_err or f"Endpoint not found: {method} {path}",
                code=server_error_code or "NOT_FOUND",
                status_code=404,
                detail=raw_err,
                secrets=secrets,
            )
        if res.status == 408:
            raise PicoTypeTimeoutError(
                raw_err or f"Operation timed out: {method} {path}",
                code=server_error_code or "TIMEOUT",
                status_code=408,
                detail=raw_err,
                secrets=secrets,
            )
        if res.status == 413:
            raise PicoTypeValidationError(
                raw_err or f"Payload too large ({method} {path})",
                code=server_error_code or "PAYLOAD_TOO_LARGE",
                status_code=413,
                detail=raw_err,
                secrets=secrets,
            )
        if res.status == 400:
            raise PicoTypeValidationError(
                raw_err or f"Bad request ({method} {path})",
                code=server_error_code or "BAD_REQUEST",
                status_code=400,
                detail=raw_err,
                secrets=secrets,
            )
        if res.status >= 500:
            raise PicoTypeServerError(
                raw_err or f"Bridge server error HTTP {res.status} ({method} {path})",
                code=server_error_code or "SERVER_ERROR",
                status_code=res.status,
                detail=raw_err,
                retryable=res.status in (502, 503, 504),
                secrets=secrets,
            )
        raise PicoTypeError(
            raw_err or f"Unexpected HTTP {res.status} ({method} {path})",
            code=server_error_code or f"HTTP_{res.status}",
            status_code=res.status,
            detail=raw_err,
            secrets=secrets,
        )

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        query: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
        idempotent: Optional[bool] = None,
        include_auth: bool = True,
    ) -> Dict[str, Any]:
        res = self._request_raw(
            method,
            path,
            query=query,
            json_body=json_body,
            timeout=timeout,
            idempotent=idempotent,
            include_auth=include_auth,
        )
        self._raise_for_status(res, method, path)
        parsed = self._decode_json_body(res.body)
        if parsed is not None:
            return parsed
        text = redact_secrets(res.body.decode("utf-8", errors="replace"), self._secrets())
        return {"ok": True, "text": text, "statusCode": res.status}

    def ping(self) -> Dict[str, Any]:
        """Probe bridge liveness via unauthenticated GET /v1/ping (falling back to GET /v1/health on 404)."""
        res = self._request_raw("GET", "/v1/ping", include_auth=False)
        if res.status == 404:
            return self._request_json("GET", "/v1/health", include_auth=True)
        self._raise_for_status(res, "GET", "/v1/ping")
        parsed = self._decode_json_body(res.body)
        if parsed is not None:
            parsed.setdefault("ok", True)
            return parsed
        return {
            "ok": True,
            "text": redact_secrets(res.body.decode("utf-8", errors="replace"), self._secrets()),
        }

    def type_text(
        self,
        text: str,
        *,
        ref: Optional[str] = None,
        snapshot_id: Optional[int] = None,
        clear: bool = False,
        submit: bool = False,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Send UTF-8 text to the headset's focused input field (or a specific @ref handle)."""
        if text is None:
            raise PicoTypeValidationError("text must not be None", code="INVALID_ARGUMENT")

        query_obj: Optional[Dict[str, Any]] = None
        if ref is not None:
            if snapshot_id is None:
                raise PicoTypeValidationError(
                    "Targeting by --ref requires --snapshot-id",
                    code="MISSING_SNAPSHOT_ID",
                )
            query_obj = {
                "ref": _normalize_ref(ref),
                "snapshotId": int(snapshot_id),
            }

        action_payload: Dict[str, Any] = {
            "type": "set_text",
            "text": text,
            "submit": bool(submit),
        }
        if clear:
            action_payload["clear"] = True
        if query_obj is not None:
            action_payload["query"] = query_obj

        type_payload: Dict[str, Any] = {
            "text": text,
            "clear": bool(clear),
            "submit": bool(submit),
        }
        if query_obj is not None:
            type_payload["query"] = query_obj

        if self.endpoint == "/v1/type":
            return self._request_json("POST", "/v1/type", json_body=type_payload, timeout=timeout, idempotent=False)

        if self.endpoint == "/v1/action":
            return self._request_json(
                "POST", "/v1/action", json_body=action_payload, timeout=timeout, idempotent=False
            )

        # Default "auto": try PicoCU canonical POST /v1/action first, fall back to POST /v1/type on 404.
        try:
            return self._request_json(
                "POST", "/v1/action", json_body=action_payload, timeout=timeout, idempotent=False
            )
        except PicoTypeNotFoundError:
            return self._request_json("POST", "/v1/type", json_body=type_payload, timeout=timeout, idempotent=False)
