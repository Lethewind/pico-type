"""Cross-platform configuration and token path resolution for pico-type.

Follows XDG Base Directory Specification on Linux/macOS (``$XDG_CONFIG_HOME/pico-type``
or ``~/.config/pico-type``) and ``%APPDATA%\\pico-type`` on Windows.
"""

from __future__ import annotations

import json
import os
import platform
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

DEFAULT_PICOCU_URL = "http://127.0.0.1:18765"
DEFAULT_TIMEOUT_SEC = 15.0
CONFIG_APP_NAME = "pico-type"


def default_config_dir(
    *,
    system_name: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    home_dir: Optional[Path] = None,
) -> Path:
    """Return the OS-appropriate configuration directory for pico-type."""
    environ = env if env is not None else os.environ
    sys_name = (system_name or platform.system()).lower()
    home = home_dir if home_dir is not None else Path.home()

    if sys_name == "windows":
        appdata = environ.get("APPDATA")
        if appdata and appdata.strip():
            return Path(appdata.strip()) / CONFIG_APP_NAME
        return home / ".config" / CONFIG_APP_NAME

    xdg = environ.get("XDG_CONFIG_HOME")
    if xdg and xdg.strip():
        return Path(xdg.strip()).expanduser() / CONFIG_APP_NAME
    return home / ".config" / CONFIG_APP_NAME


def default_config_file(
    *,
    system_name: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    home_dir: Optional[Path] = None,
) -> Path:
    """Return the default JSON configuration file path."""
    return default_config_dir(system_name=system_name, env=env, home_dir=home_dir) / "config.json"


def default_token_file(
    *,
    system_name: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    home_dir: Optional[Path] = None,
) -> Path:
    """Return the default Bearer token file path."""
    return default_config_dir(system_name=system_name, env=env, home_dir=home_dir) / "token"


def load_config_file(path: Path) -> Dict[str, Any]:
    """Load optional JSON config file if present. Returns empty dict if absent."""
    if not path.is_file():
        return {}
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid JSON in config file '{path}': {exc}") from None
    if not isinstance(parsed, dict):
        raise ValueError(f"Config file '{path}' must contain a JSON object")
    return parsed


@dataclass
class ResolvedConfig:
    """Merged runtime configuration from CLI flags, environment, and config directory."""

    url: str
    token: Optional[str] = None
    token_file: Optional[str] = None
    token_file_explicit: bool = False
    bridge_cmd: Optional[str] = None
    timeout: Optional[float] = None
    insecure_tls: bool = False
    endpoint: str = "auto"
    adb_serial: Optional[str] = None
    adb_bin: str = "adb"


def _first_non_empty(*values: Optional[str]) -> Optional[str]:
    for val in values:
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _parse_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() in ("1", "true", "yes")
    return False


def resolve_config(
    *,
    url: Optional[str] = None,
    token: Optional[str] = None,
    token_file: Optional[str] = None,
    bridge_cmd: Optional[str] = None,
    timeout: Optional[float] = None,
    insecure_tls: Optional[bool] = None,
    endpoint: Optional[str] = None,
    adb_serial: Optional[str] = None,
    adb_bin: Optional[str] = None,
    config_file: Optional[Path] = None,
    system_name: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    home_dir: Optional[Path] = None,
) -> ResolvedConfig:
    """Resolve configuration with precedence: CLI args > env vars > config.json > defaults."""
    environ = env if env is not None else os.environ
    cfg_dir = default_config_dir(system_name=system_name, env=environ, home_dir=home_dir)
    cfg_path = config_file if config_file is not None else (cfg_dir / "config.json")
    file_cfg = load_config_file(cfg_path)

    resolved_url = (
        _first_non_empty(
            url,
            environ.get("PICO_TYPE_URL"),
            environ.get("PICOCU_URL"),
            str(file_cfg["url"]) if file_cfg.get("url") is not None else None,
        )
        or DEFAULT_PICOCU_URL
    )

    resolved_token = _first_non_empty(
        token,
        environ.get("PICO_TYPE_TOKEN"),
        environ.get("PICOCU_TOKEN"),
    )

    explicit_tf = _first_non_empty(
        token_file,
        environ.get("PICO_TYPE_TOKEN_FILE"),
        environ.get("PICOCU_TOKEN_FILE"),
        str(file_cfg["token_file"]) if file_cfg.get("token_file") is not None else None,
    )
    resolved_tf: Optional[str] = explicit_tf
    tf_explicit = explicit_tf is not None

    if resolved_token is None and resolved_tf is None:
        for candidate in (cfg_dir / "token", cfg_dir / "picocu.token"):
            if candidate.is_file():
                resolved_tf = str(candidate)
                tf_explicit = False
                break

    resolved_bridge = _first_non_empty(
        bridge_cmd,
        environ.get("PICO_TYPE_BRIDGE_CMD"),
        environ.get("PICOCU_BRIDGE_CMD"),
        str(file_cfg["bridge_cmd"]) if file_cfg.get("bridge_cmd") is not None else None,
    )

    resolved_timeout: Optional[float] = timeout
    if resolved_timeout is None:
        env_to = _first_non_empty(
            environ.get("PICO_TYPE_TIMEOUT"),
            environ.get("PICOCU_TIMEOUT"),
            str(file_cfg["timeout"]) if file_cfg.get("timeout") is not None else None,
        )
        if env_to is not None:
            try:
                resolved_timeout = float(env_to)
            except ValueError:
                raise ValueError(f"Invalid timeout value: {env_to!r}") from None

    if insecure_tls is True:
        resolved_insecure = True
    elif insecure_tls is False:
        resolved_insecure = _parse_bool(
            _first_non_empty(
                environ.get("PICO_TYPE_INSECURE_TLS"),
                environ.get("PICOCU_INSECURE_TLS"),
            )
            or file_cfg.get("insecure_tls")
        )
    else:
        resolved_insecure = _parse_bool(
            _first_non_empty(
                environ.get("PICO_TYPE_INSECURE_TLS"),
                environ.get("PICOCU_INSECURE_TLS"),
            )
            or file_cfg.get("insecure_tls")
        )

    resolved_endpoint = (
        _first_non_empty(
            endpoint,
            environ.get("PICO_TYPE_ENDPOINT"),
            str(file_cfg["endpoint"]) if file_cfg.get("endpoint") is not None else None,
        )
        or "auto"
    )

    resolved_serial = _first_non_empty(
        adb_serial,
        environ.get("PICO_TYPE_ADB_SERIAL"),
        environ.get("ANDROID_SERIAL"),
        str(file_cfg["adb_serial"]) if file_cfg.get("adb_serial") is not None else None,
    )

    resolved_adb_bin = (
        _first_non_empty(
            adb_bin,
            environ.get("PICO_TYPE_ADB_BIN"),
            environ.get("ADB"),
            str(file_cfg["adb_bin"]) if file_cfg.get("adb_bin") is not None else None,
        )
        or "adb"
    )

    return ResolvedConfig(
        url=resolved_url,
        token=resolved_token,
        token_file=resolved_tf,
        token_file_explicit=tf_explicit,
        bridge_cmd=resolved_bridge,
        timeout=resolved_timeout,
        insecure_tls=resolved_insecure,
        endpoint=resolved_endpoint,
        adb_serial=resolved_serial,
        adb_bin=resolved_adb_bin,
    )
