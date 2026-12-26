"""Tests for cross-platform clipboard read/write abstraction."""

from __future__ import annotations

import subprocess
import unittest
from typing import List

import _bootstrap  # noqa: F401
from pico_type.client import PicoTypeValidationError
from pico_type.clipboard import clipboard_candidates, read_clipboard, write_clipboard


class TestClipboard(unittest.TestCase):
    def test_candidates_per_platform(self) -> None:
        self.assertEqual(clipboard_candidates(mode="read", system_name="Darwin", env={})[0], ["pbpaste"])
        self.assertEqual(clipboard_candidates(mode="write", system_name="Darwin", env={})[0], ["pbcopy"])

        self.assertEqual(clipboard_candidates(mode="read", system_name="Windows", env={})[0][0], "powershell")
        self.assertEqual(clipboard_candidates(mode="write", system_name="Windows", env={})[0], ["clip"])

        x11_read = [c[0] for c in clipboard_candidates(mode="read", system_name="Linux", env={})]
        self.assertEqual(x11_read[0], "xclip")
        self.assertIn("xsel", x11_read)
        self.assertIn("wl-paste", x11_read)

        wayland_read = [
            c[0]
            for c in clipboard_candidates(
                mode="read",
                system_name="Linux",
                env={"WAYLAND_DISPLAY": "wayland-0"},
            )
        ]
        self.assertEqual(wayland_read[0], "wl-paste")

        wayland_write = [
            c[0]
            for c in clipboard_candidates(
                mode="write",
                system_name="Linux",
                env={"WAYLAND_DISPLAY": "wayland-0"},
            )
        ]
        self.assertEqual(wayland_write[0], "wl-copy")

    def test_env_override_and_syntax_error(self) -> None:
        cmds = clipboard_candidates(
            mode="read",
            system_name="Linux",
            env={"PICO_TYPE_CLIPBOARD_CMD": "custom-clip --utf8"},
        )
        self.assertEqual(cmds, [["custom-clip", "--utf8"]])

        with self.assertRaises(PicoTypeValidationError) as ctx:
            clipboard_candidates(
                mode="read",
                system_name="Linux",
                env={"PICOCU_CLIPBOARD_CMD": "unterminated 'quote"},
            )
        self.assertEqual(ctx.exception.code, "INVALID_CONFIG")

    def test_read_clipboard_utf8_and_fallback(self) -> None:
        calls: List[List[str]] = []

        def fake_which(name: str):
            return f"/usr/bin/{name}" if name in ("xclip", "xsel") else None

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if cmd[0] == "xclip":
                return subprocess.CompletedProcess(cmd, 1, stdout=b"", stderr=b"display unavailable")
            return subprocess.CompletedProcess(cmd, 0, stdout="你好剪贴板 🚀\n".encode("utf-8"), stderr=b"")

        text = read_clipboard(system_name="Linux", env={}, runner=fake_run, which_fn=fake_which)
        self.assertEqual(text, "你好剪贴板 🚀\n")
        self.assertEqual([c[0] for c in calls], ["xclip", "xsel"])

    def test_read_clipboard_unavailable_and_all_fail(self) -> None:
        with self.assertRaises(PicoTypeValidationError) as ctx1:
            read_clipboard(system_name="Linux", env={}, which_fn=lambda _: None)
        self.assertEqual(ctx1.exception.code, "CLIPBOARD_UNAVAILABLE")

        def fail_run(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 1, stdout=b"", stderr=b"boom")

        with self.assertRaises(PicoTypeValidationError) as ctx2:
            read_clipboard(
                system_name="Darwin",
                env={},
                runner=fail_run,
                which_fn=lambda name: "/usr/bin/pbpaste" if name == "pbpaste" else None,
            )
        self.assertEqual(ctx2.exception.code, "CLIPBOARD_READ_FAILED")

    def test_write_clipboard_success_and_error(self) -> None:
        captured = {}

        def ok_run(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["input"] = kwargs.get("input")
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

        write_clipboard(
            "中文写入测试",
            system_name="Darwin",
            env={},
            runner=ok_run,
            which_fn=lambda name: "/usr/bin/pbcopy" if name == "pbcopy" else None,
        )
        self.assertEqual(captured["cmd"], ["pbcopy"])
        self.assertEqual(captured["input"], "中文写入测试".encode("utf-8"))

        with self.assertRaises(PicoTypeValidationError) as ctx:
            write_clipboard("hi", system_name="Darwin", env={}, which_fn=lambda _: None)
        self.assertEqual(ctx.exception.code, "CLIPBOARD_UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
