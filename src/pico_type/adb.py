"""Local ADB fallback channel for pico-type.

Supports:
  1. ADBKeyboard broadcast input (full UTF-8 / Chinese / Emoji when ADBKeyboard IME is active).
  2. Built-in Android ``input text`` fallback for printable ASCII text when no IME bridge is installed.
"""

from __future__ import annotations

import base64
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from .client import PicoTypeConnectionError, PicoTypeError, PicoTypeTimeoutError, PicoTypeValidationError

ADB_KEYBOARD_IME = "com.android.adbkeyboard/.AdbIME"
PICOCU_REPO_URL = "https://github.com/Lethewind/picocu"
DEFAULT_ADB_TIMEOUT_SEC = 15.0

# Characters that require backslash escaping for Android's `input text` shell command.
_INPUT_TEXT_ESCAPE_CHARS = set(r"""\'"`$|&;()<>?*[]{}~#!^""")


@dataclass
class AdbResult:
    ok: bool
    mode: str
    detail: str
    hint: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "ok": self.ok,
            "channel": "adb",
            "mode": self.mode,
            "detail": self.detail,
        }
        if self.hint:
            data["hint"] = self.hint
        return data


def _build_adb_cmd(adb_bin: str, serial: Optional[str], *args: str) -> List[str]:
    cmd = [adb_bin]
    if serial and serial.strip():
        cmd.extend(["-s", serial.strip()])
    cmd.extend(args)
    return cmd


def _run_adb(
    adb_bin: str,
    serial: Optional[str],
    args: List[str],
    *,
    timeout: float = DEFAULT_ADB_TIMEOUT_SEC,
    runner: Optional[Callable[..., subprocess.CompletedProcess]] = None,
    which_fn: Optional[Callable[[str], Optional[str]]] = None,
) -> subprocess.CompletedProcess:
    find_bin = which_fn or shutil.which
    if not find_bin(adb_bin):
        raise PicoTypeConnectionError(
            f"ADB executable not found: {adb_bin!r}",
            code="ADB_NOT_FOUND",
            hint="Install Android Platform Tools (adb) or use wireless LAN mode with PicoCU.",
        )

    exec_run = runner or subprocess.run
    cmd = _build_adb_cmd(adb_bin, serial, *args)
    try:
        return exec_run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise PicoTypeTimeoutError(
            f"ADB command timed out after {timeout:.1f}s",
            code="ADB_TIMEOUT",
            retryable=True,
        ) from None
    except OSError as exc:
        raise PicoTypeConnectionError(
            f"Failed to execute adb: {exc.strerror or type(exc).__name__}",
            code="ADB_EXEC_ERROR",
        ) from None


def _decode_bytes(raw: Any) -> str:
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace").strip()
    return str(raw or "").strip()


def is_printable_ascii(text: str) -> bool:
    """Return True if every character is printable ASCII (0x20..0x7E)."""
    return all(0x20 <= ord(ch) <= 0x7E for ch in text)


def escape_adb_input_text(text: str) -> str:
    """Escape printable ASCII text for ``adb shell input text <escaped>``."""
    out: List[str] = []
    for ch in text:
        if ch == " ":
            out.append("%s")
        elif ch == "%":
            out.append("\\%")
        elif ch in _INPUT_TEXT_ESCAPE_CHARS:
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def detect_adb_keyboard(
    *,
    adb_bin: str = "adb",
    serial: Optional[str] = None,
    timeout: float = DEFAULT_ADB_TIMEOUT_SEC,
    runner: Optional[Callable[..., subprocess.CompletedProcess]] = None,
    which_fn: Optional[Callable[[str], Optional[str]]] = None,
) -> bool:
    """Check whether ADBKeyboard is the currently active IME on the headset."""
    proc = _run_adb(
        adb_bin,
        serial,
        ["shell", "settings", "get", "secure", "default_input_method"],
        timeout=timeout,
        runner=runner,
        which_fn=which_fn,
    )
    if proc.returncode != 0:
        return False
    active_ime = _decode_bytes(proc.stdout)
    return "adbkeyboard" in active_ime.lower() or active_ime == ADB_KEYBOARD_IME


def adb_ping(
    *,
    adb_bin: str = "adb",
    serial: Optional[str] = None,
    timeout: float = DEFAULT_ADB_TIMEOUT_SEC,
    runner: Optional[Callable[..., subprocess.CompletedProcess]] = None,
    which_fn: Optional[Callable[[str], Optional[str]]] = None,
) -> Dict[str, Any]:
    """Check local ADB device connectivity via ``adb get-state``."""
    proc = _run_adb(
        adb_bin,
        serial,
        ["get-state"],
        timeout=timeout,
        runner=runner,
        which_fn=which_fn,
    )
    stdout = _decode_bytes(proc.stdout)
    stderr = _decode_bytes(proc.stderr)
    if proc.returncode != 0 or stdout != "device":
        raise PicoTypeConnectionError(
            stderr or f"ADB device not ready (state={stdout or 'unknown'})",
            code="ADB_DEVICE_UNAVAILABLE",
            detail=stderr or stdout,
            hint="Connect your headset via USB/ADB, or install PicoCU for wireless LAN typing.",
        )
    has_ime = detect_adb_keyboard(
        adb_bin=adb_bin,
        serial=serial,
        timeout=timeout,
        runner=runner,
        which_fn=which_fn,
    )
    return {
        "ok": True,
        "channel": "adb",
        "state": stdout,
        "adbKeyboardActive": has_ime,
    }


def send_text_via_adb(
    text: str,
    *,
    clear: bool = False,
    submit: bool = False,
    adb_bin: str = "adb",
    serial: Optional[str] = None,
    timeout: float = DEFAULT_ADB_TIMEOUT_SEC,
    runner: Optional[Callable[..., subprocess.CompletedProcess]] = None,
    which_fn: Optional[Callable[[str], Optional[str]]] = None,
) -> Dict[str, Any]:
    """Send text to a connected headset over local ADB.

    Automatically uses ADBKeyboard Base64 broadcast (full UTF-8 / Chinese / Emoji)
    when ADBKeyboard is active; otherwise falls back to ``adb shell input text``
    for printable ASCII and guides users to PicoCU for wireless UTF-8 input.
    """
    if text is None:
        raise PicoTypeValidationError("text must not be None", code="INVALID_ARGUMENT")

    # Verify device reachability first so connection errors are clear and immediate.
    state_proc = _run_adb(
        adb_bin,
        serial,
        ["get-state"],
        timeout=timeout,
        runner=runner,
        which_fn=which_fn,
    )
    state_out = _decode_bytes(state_proc.stdout)
    state_err = _decode_bytes(state_proc.stderr)
    if state_proc.returncode != 0 or state_out != "device":
        raise PicoTypeConnectionError(
            state_err or f"ADB device not ready (state={state_out or 'unknown'})",
            code="ADB_DEVICE_UNAVAILABLE",
            detail=state_err or state_out,
            hint="Check USB debugging / `adb devices`, or use wireless LAN mode with PicoCU.",
        )

    use_adb_keyboard = detect_adb_keyboard(
        adb_bin=adb_bin,
        serial=serial,
        timeout=timeout,
        runner=runner,
        which_fn=which_fn,
    )

    if use_adb_keyboard:
        if clear:
            clr_proc = _run_adb(
                adb_bin,
                serial,
                ["shell", "am", "broadcast", "-a", "ADB_CLEAR_TEXT"],
                timeout=timeout,
                runner=runner,
                which_fn=which_fn,
            )
            if clr_proc.returncode != 0:
                err = _decode_bytes(clr_proc.stderr) or _decode_bytes(clr_proc.stdout)
                raise PicoTypeError(
                    f"ADBKeyboard clear failed: {err}",
                    code="ADB_INPUT_FAILED",
                    detail=err,
                )

        if text:
            b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
            send_proc = _run_adb(
                adb_bin,
                serial,
                ["shell", "am", "broadcast", "-a", "ADB_INPUT_B64", "--es", "msg", b64],
                timeout=timeout,
                runner=runner,
                which_fn=which_fn,
            )
            if send_proc.returncode != 0:
                err = _decode_bytes(send_proc.stderr) or _decode_bytes(send_proc.stdout)
                raise PicoTypeError(
                    f"ADBKeyboard broadcast failed: {err}",
                    code="ADB_INPUT_FAILED",
                    detail=err,
                )

        if submit:
            sub_proc = _run_adb(
                adb_bin,
                serial,
                ["shell", "input", "keyevent", "66"],
                timeout=timeout,
                runner=runner,
                which_fn=which_fn,
            )
            if sub_proc.returncode != 0:
                err = _decode_bytes(sub_proc.stderr) or _decode_bytes(sub_proc.stdout)
                raise PicoTypeError(
                    f"ADB submit keyevent failed: {err}",
                    code="ADB_SUBMIT_FAILED",
                    detail=err,
                )

        return AdbResult(
            ok=True,
            mode="adb-keyboard",
            detail="Sent via ADBKeyboard UTF-8 broadcast",
        ).to_dict()

    # Standard Android `adb shell input text` fallback (printable ASCII only).
    if text and not is_printable_ascii(text):
        raise PicoTypeValidationError(
            "ADB fallback (`input text`) only supports printable ASCII; non-ASCII / Chinese / Emoji "
            "requires PicoCU wireless LAN mode or an active ADBKeyboard IME.",
            code="ADB_NON_ASCII_UNSUPPORTED",
            hint=(
                f"Install PicoCU ({PICOCU_REPO_URL}) for one-click wireless UTF-8/Chinese input "
                "over LAN without USB, or switch the headset IME to ADBKeyboard for USB fallback."
            ),
        )

    if clear:
        # Best-effort clear via Ctrl+A then DEL (Android 11+ keycombination).
        _run_adb(
            adb_bin,
            serial,
            ["shell", "input", "keycombination", "113", "29"],
            timeout=timeout,
            runner=runner,
            which_fn=which_fn,
        )
        _run_adb(
            adb_bin,
            serial,
            ["shell", "input", "keyevent", "67"],
            timeout=timeout,
            runner=runner,
            which_fn=which_fn,
        )

    if text:
        escaped = escape_adb_input_text(text)
        send_proc = _run_adb(
            adb_bin,
            serial,
            ["shell", "input", "text", escaped],
            timeout=timeout,
            runner=runner,
            which_fn=which_fn,
        )
        if send_proc.returncode != 0:
            err = _decode_bytes(send_proc.stderr) or _decode_bytes(send_proc.stdout)
            raise PicoTypeError(
                f"ADB input text failed: {err}",
                code="ADB_INPUT_FAILED",
                detail=err,
            )

    if submit:
        sub_proc = _run_adb(
            adb_bin,
            serial,
            ["shell", "input", "keyevent", "66"],
            timeout=timeout,
            runner=runner,
            which_fn=which_fn,
        )
        if sub_proc.returncode != 0:
            err = _decode_bytes(sub_proc.stderr) or _decode_bytes(sub_proc.stdout)
            raise PicoTypeError(
                f"ADB submit keyevent failed: {err}",
                code="ADB_SUBMIT_FAILED",
                detail=err,
            )

    return AdbResult(
        ok=True,
        mode="adb-input-text",
        detail="Sent ASCII via adb shell input text",
        hint=f"Tip: Install PicoCU ({PICOCU_REPO_URL}) to unlock wireless Chinese/UTF-8 input over LAN.",
    ).to_dict()
