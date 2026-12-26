"""Cross-platform host clipboard reader and writer (zero third-party dependencies)."""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Callable, List, Mapping, Optional

from .client import PicoTypeValidationError

DEFAULT_CLIPBOARD_TIMEOUT_SEC = 5.0


def clipboard_candidates(
    *,
    mode: str = "read",
    system_name: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
) -> List[List[str]]:
    """Return ordered cross-platform clipboard commands for reading or writing."""
    if mode not in ("read", "write"):
        raise PicoTypeValidationError(f"Unsupported clipboard mode: {mode!r}", code="INVALID_ARGUMENT")

    environ = env if env is not None else os.environ
    env_keys = (
        ("PICO_TYPE_CLIPBOARD_CMD", "PICOCU_CLIPBOARD_CMD")
        if mode == "read"
        else ("PICO_TYPE_CLIPBOARD_WRITE_CMD",)
    )
    for key in env_keys:
        override = environ.get(key)
        if override and override.strip():
            try:
                parsed = shlex.split(override.strip())
            except ValueError as exc:
                raise PicoTypeValidationError(
                    f"Invalid {key} syntax: {exc}",
                    code="INVALID_CONFIG",
                ) from None
            return [parsed] if parsed else []

    sys_name = (system_name or platform.system()).lower()
    candidates: List[List[str]] = []

    if mode == "read":
        if sys_name == "darwin":
            candidates.append(["pbpaste"])
        elif sys_name == "windows":
            candidates.extend(
                [
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-Clipboard"],
                    ["pwsh", "-NoProfile", "-NonInteractive", "-Command", "Get-Clipboard"],
                ]
            )
        else:
            if environ.get("WAYLAND_DISPLAY"):
                candidates.append(["wl-paste", "--no-newline"])
                candidates.append(["wl-paste"])
            candidates.extend(
                [
                    ["xclip", "-o", "-selection", "clipboard"],
                    ["xsel", "--clipboard", "--output"],
                    ["wl-paste", "--no-newline"],
                    ["wl-paste"],
                    ["pbpaste"],
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "Get-Clipboard"],
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-Clipboard"],
                ]
            )
    else:
        if sys_name == "darwin":
            candidates.append(["pbcopy"])
        elif sys_name == "windows":
            candidates.extend(
                [
                    ["clip"],
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Set-Clipboard"],
                    ["pwsh", "-NoProfile", "-NonInteractive", "-Command", "Set-Clipboard"],
                ]
            )
        else:
            if environ.get("WAYLAND_DISPLAY"):
                candidates.append(["wl-copy"])
            candidates.extend(
                [
                    ["xclip", "-i", "-selection", "clipboard"],
                    ["xsel", "--clipboard", "--input"],
                    ["wl-copy"],
                    ["pbcopy"],
                    ["clip.exe"],
                ]
            )

    deduped: List[List[str]] = []
    seen = set()
    for cmd in candidates:
        key = tuple(cmd)
        if key not in seen:
            seen.add(key)
            deduped.append(cmd)
    return deduped


def read_clipboard(
    *,
    system_name: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    runner: Optional[Callable[..., subprocess.CompletedProcess]] = None,
    which_fn: Optional[Callable[[str], Optional[str]]] = None,
    timeout: float = DEFAULT_CLIPBOARD_TIMEOUT_SEC,
) -> str:
    """Read UTF-8 text from the host system clipboard across macOS/Linux/Windows."""
    exec_run = runner or subprocess.run
    find_bin = which_fn or shutil.which
    tried: List[str] = []
    errors: List[str] = []

    for cmd in clipboard_candidates(mode="read", system_name=system_name, env=env):
        exe = cmd[0]
        if not find_bin(exe):
            continue
        tried.append(exe)
        try:
            proc = exec_run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                check=False,
            )
            if proc.returncode == 0:
                raw = proc.stdout if isinstance(proc.stdout, bytes) else str(proc.stdout or "").encode("utf-8")
                return raw.decode("utf-8", errors="replace")
            err = proc.stderr
            if isinstance(err, bytes):
                err = err.decode("utf-8", errors="replace")
            errors.append(f"{Path(exe).name} (rc={proc.returncode}): {(err or '').strip()}")
        except Exception as exc:
            errors.append(f"{Path(exe).name}: {type(exc).__name__}")

    if not tried:
        raise PicoTypeValidationError(
            "No supported clipboard utility found (tried pbpaste, wl-paste, xclip, xsel, powershell). "
            "Install one or pipe text via stdin instead.",
            code="CLIPBOARD_UNAVAILABLE",
        )
    raise PicoTypeValidationError(
        f"Failed to read clipboard ({'; '.join(errors)})",
        code="CLIPBOARD_READ_FAILED",
    )


def write_clipboard(
    text: str,
    *,
    system_name: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    runner: Optional[Callable[..., subprocess.CompletedProcess]] = None,
    which_fn: Optional[Callable[[str], Optional[str]]] = None,
    timeout: float = DEFAULT_CLIPBOARD_TIMEOUT_SEC,
) -> None:
    """Write UTF-8 text to the host system clipboard across macOS/Linux/Windows."""
    exec_run = runner or subprocess.run
    find_bin = which_fn or shutil.which
    tried: List[str] = []
    errors: List[str] = []
    payload = text.encode("utf-8")

    for cmd in clipboard_candidates(mode="write", system_name=system_name, env=env):
        exe = cmd[0]
        if not find_bin(exe):
            continue
        tried.append(exe)
        try:
            proc = exec_run(
                cmd,
                input=payload,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                check=False,
            )
            if proc.returncode == 0:
                return
            err = proc.stderr
            if isinstance(err, bytes):
                err = err.decode("utf-8", errors="replace")
            errors.append(f"{Path(exe).name} (rc={proc.returncode}): {(err or '').strip()}")
        except Exception as exc:
            errors.append(f"{Path(exe).name}: {type(exc).__name__}")

    if not tried:
        raise PicoTypeValidationError(
            "No supported clipboard write utility found (tried pbcopy, wl-copy, xclip, xsel, clip).",
            code="CLIPBOARD_UNAVAILABLE",
        )
    raise PicoTypeValidationError(
        f"Failed to write clipboard ({'; '.join(errors)})",
        code="CLIPBOARD_WRITE_FAILED",
    )
