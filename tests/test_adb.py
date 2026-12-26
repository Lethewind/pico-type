"""Tests for local ADB fallback channel (ADBKeyboard UTF-8 & ASCII input text)."""

from __future__ import annotations

import base64
import subprocess
import unittest
from typing import List

import _bootstrap  # noqa: F401
from pico_type.adb import (
    ADB_KEYBOARD_IME,
    adb_ping,
    escape_adb_input_text,
    is_printable_ascii,
    send_text_via_adb,
)
from pico_type.client import (
    PicoTypeConnectionError,
    PicoTypeTimeoutError,
    PicoTypeValidationError,
)


class TestAdbFallback(unittest.TestCase):
    def test_escape_adb_input_text_and_ascii_check(self) -> None:
        self.assertTrue(is_printable_ascii("https://example.com/a?x=1&y=2"))
        self.assertFalse(is_printable_ascii("你好 PICO"))
        self.assertFalse(is_printable_ascii("hello\nworld"))

        escaped = escape_adb_input_text("hello world&a=1")
        self.assertEqual(escaped, r"hello%sworld\&a=1")

    def test_adb_not_found(self) -> None:
        with self.assertRaises(PicoTypeConnectionError) as ctx:
            send_text_via_adb("hello", which_fn=lambda _: None)
        self.assertEqual(ctx.exception.code, "ADB_NOT_FOUND")

    def test_adb_device_unavailable(self) -> None:
        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 1, stdout=b"", stderr=b"error: no devices/emulators found")

        with self.assertRaises(PicoTypeConnectionError) as ctx:
            send_text_via_adb("hello", runner=fake_run, which_fn=lambda _: "/usr/bin/adb")
        self.assertEqual(ctx.exception.code, "ADB_DEVICE_UNAVAILABLE")

    def test_adb_keyboard_broadcast_utf8_clear_and_submit(self) -> None:
        commands: List[List[str]] = []

        def fake_run(cmd, **kwargs):
            commands.append(cmd)
            if "get-state" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=b"device\n", stderr=b"")
            if "default_input_method" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=f"{ADB_KEYBOARD_IME}\n".encode("utf-8"), stderr=b"")
            return subprocess.CompletedProcess(cmd, 0, stdout=b"Broadcast completed: result=0\n", stderr=b"")

        text = "中文输入测试 🚀"
        resp = send_text_via_adb(
            text,
            clear=True,
            submit=True,
            serial="EMU001",
            runner=fake_run,
            which_fn=lambda _: "/usr/bin/adb",
        )
        self.assertTrue(resp["ok"])
        self.assertEqual(resp["mode"], "adb-keyboard")
        self.assertTrue(all(c[:3] == ["adb", "-s", "EMU001"] for c in commands))

        expected_b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
        self.assertIn(["adb", "-s", "EMU001", "shell", "am", "broadcast", "-a", "ADB_CLEAR_TEXT"], commands)
        self.assertIn(
            ["adb", "-s", "EMU001", "shell", "am", "broadcast", "-a", "ADB_INPUT_B64", "--es", "msg", expected_b64],
            commands,
        )
        self.assertIn(["adb", "-s", "EMU001", "shell", "input", "keyevent", "66"], commands)

    def test_adb_ascii_fallback_and_non_ascii_guidance(self) -> None:
        commands: List[List[str]] = []

        def fake_run(cmd, **kwargs):
            commands.append(cmd)
            if "get-state" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=b"device\n", stderr=b"")
            if "default_input_method" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=b"com.example.ime/.LatinIME\n", stderr=b"")
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

        # Non-ASCII fails clearly and recommends PicoCU
        with self.assertRaises(PicoTypeValidationError) as ctx:
            send_text_via_adb("无线中文测试", runner=fake_run, which_fn=lambda _: "/usr/bin/adb")
        self.assertEqual(ctx.exception.code, "ADB_NON_ASCII_UNSUPPORTED")
        self.assertIn("Lethewind/picocu", ctx.exception.hint or "")

        # Printable ASCII succeeds via `adb shell input text` with PicoCU tip
        commands.clear()
        resp = send_text_via_adb(
            "hello world",
            clear=True,
            submit=True,
            runner=fake_run,
            which_fn=lambda _: "/usr/bin/adb",
        )
        self.assertTrue(resp["ok"])
        self.assertEqual(resp["mode"], "adb-input-text")
        self.assertIn("Lethewind/picocu", resp.get("hint", ""))
        self.assertIn(["adb", "shell", "input", "text", "hello%sworld"], commands)
        self.assertIn(["adb", "shell", "input", "keyevent", "66"], commands)

    def test_adb_ping_and_timeout(self) -> None:
        def ok_run(cmd, **kwargs):
            if "get-state" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=b"device\n", stderr=b"")
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{ADB_KEYBOARD_IME}\n".encode("utf-8"), stderr=b"")

        ping_resp = adb_ping(runner=ok_run, which_fn=lambda _: "/usr/bin/adb")
        self.assertTrue(ping_resp["ok"])
        self.assertTrue(ping_resp["adbKeyboardActive"])

        def timeout_run(cmd, **kwargs):
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=1.0)

        with self.assertRaises(PicoTypeTimeoutError) as ctx:
            adb_ping(timeout=1.0, runner=timeout_run, which_fn=lambda _: "/usr/bin/adb")
        self.assertEqual(ctx.exception.code, "ADB_TIMEOUT")


if __name__ == "__main__":
    unittest.main()
