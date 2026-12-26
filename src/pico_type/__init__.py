"""pico-type: Cross-device wireless UTF-8 / Chinese input bridge for PICO / Android XR headsets."""

from __future__ import annotations

from .adb import AdbResult, adb_ping, send_text_via_adb
from .cli import build_parser, main
from .client import (
    DEFAULT_PICOCU_URL,
    PicoTypeAuthError,
    PicoTypeBridgeError,
    PicoTypeClient,
    PicoTypeConnectionError,
    PicoTypeError,
    PicoTypeNotFoundError,
    PicoTypeServerError,
    PicoTypeTimeoutError,
    PicoTypeValidationError,
    is_private_or_loopback_host,
    redact_secrets,
    validate_token_value,
)
from .clipboard import clipboard_candidates, read_clipboard, write_clipboard
from .config import ResolvedConfig, default_config_dir, default_token_file, resolve_config

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "DEFAULT_PICOCU_URL",
    "AdbResult",
    "PicoTypeAuthError",
    "PicoTypeBridgeError",
    "PicoTypeClient",
    "PicoTypeConnectionError",
    "PicoTypeError",
    "PicoTypeNotFoundError",
    "PicoTypeServerError",
    "PicoTypeTimeoutError",
    "PicoTypeValidationError",
    "ResolvedConfig",
    "adb_ping",
    "build_parser",
    "clipboard_candidates",
    "default_config_dir",
    "default_token_file",
    "is_private_or_loopback_host",
    "main",
    "read_clipboard",
    "redact_secrets",
    "resolve_config",
    "send_text_via_adb",
    "validate_token_value",
    "write_clipboard",
]
