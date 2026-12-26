"""End-to-end CLI tests for pico-type."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _bootstrap  # noqa: F401
from pico_type.cli import main
from test_client import _MockBridgeServer


class _FakeStdin(io.StringIO):
    def __init__(self, text: str, *, is_tty: bool = False) -> None:
        super().__init__(text)
        self._is_tty = is_tty

    def isatty(self) -> bool:
        return self._is_tty


class TestCli(unittest.TestCase):
    def setUp(self) -> None:
        self.test_tok = "cli-" + "m" * 24
        self.mock = _MockBridgeServer(self.test_tok)

    def tearDown(self) -> None:
        self.mock.close()

    def _run_main(
        self,
        argv,
        *,
        stdin=None,
        clipboard_reader=None,
        env_patch=None,
    ):
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("PICOCU_") and not k.startswith("PICO_TYPE_")
        }
        if env_patch:
            clean_env.update(env_patch)
        with mock.patch.dict(os.environ, clean_env, clear=True):
            with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                kwargs = {}
                if stdin is not None:
                    kwargs["stdin"] = stdin
                if clipboard_reader is not None:
                    kwargs["clipboard_reader"] = clipboard_reader
                rc = main(argv, **kwargs)
        return rc, stdout_buf.getvalue(), stderr_buf.getvalue()

    def test_version_and_ping(self) -> None:
        rc, out, err = self._run_main(["--version"])
        self.assertEqual(rc, 0)
        self.assertIn("pico-type", out)
        self.assertEqual(err, "")

        rc_ping, out_ping, err_ping = self._run_main(["--url", self.mock.base_url, "--ping", "--json"])
        self.assertEqual(rc_ping, 0, msg=err_ping)
        payload = json.loads(out_ping)
        self.assertTrue(payload["ok"])
        self.assertEqual(self.mock.requests[-1]["path"], "/v1/ping")

    def test_positional_stdin_clipboard_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tf = Path(td) / "token"
            tf.write_text(self.test_tok + "\n", encoding="utf-8")

            # 1. Positional Chinese + Emoji + URL with --clear --submit --json
            rc1, out1, err1 = self._run_main(
                [
                    "--url",
                    self.mock.base_url,
                    "--token-file",
                    str(tf),
                    "--clear",
                    "--submit",
                    "--json",
                    "你好 PICO 🚀 https://example.com/auth",
                ]
            )
            self.assertEqual(rc1, 0, msg=err1)
            j1 = json.loads(out1)
            self.assertTrue(j1["ok"])
            self.assertEqual(j1["source"], "arg")
            self.assertEqual(self.mock.requests[-1]["json_body"]["text"], "你好 PICO 🚀 https://example.com/auth")

            # 2. Stdin pipe (strips single trailing newline by default)
            rc2, out2, err2 = self._run_main(
                ["--url", self.mock.base_url, "--token-file", str(tf)],
                stdin=_FakeStdin("https://example.com/code?v=123\n", is_tty=False),
            )
            self.assertEqual(rc2, 0, msg=err2)
            self.assertIn("Sent", out2)
            self.assertEqual(self.mock.requests[-1]["json_body"]["text"], "https://example.com/code?v=123")

            # 3. Stdin with --keep-newline preserves trailing newline
            rc2b, _, err2b = self._run_main(
                ["--url", self.mock.base_url, "--token-file", str(tf), "--keep-newline", "--quiet"],
                stdin=_FakeStdin("line1\n", is_tty=False),
            )
            self.assertEqual(rc2b, 0, msg=err2b)
            self.assertEqual(self.mock.requests[-1]["json_body"]["text"], "line1\n")

            # 4. Clipboard source
            rc3, _, err3 = self._run_main(
                ["--url", self.mock.base_url, "--token-file", str(tf), "--clipboard", "--submit"],
                clipboard_reader=lambda: "来自剪贴板的文本\r\n",
            )
            self.assertEqual(rc3, 0, msg=err3)
            self.assertEqual(self.mock.requests[-1]["json_body"]["text"], "来自剪贴板的文本")

            # 5. Clear-only on TTY without text
            rc4, _, err4 = self._run_main(
                ["--url", self.mock.base_url, "--token-file", str(tf), "--clear"],
                stdin=_FakeStdin("", is_tty=True),
            )
            self.assertEqual(rc4, 0, msg=err4)
            self.assertEqual(self.mock.requests[-1]["json_body"]["text"], "")
            self.assertTrue(self.mock.requests[-1]["json_body"]["clear"])

    def test_validation_errors_return_exit_2(self) -> None:
        # Combining positional text + --clipboard
        rc1, _, err1 = self._run_main(["--clipboard", "hello"])
        self.assertEqual(rc1, 2)
        self.assertEqual(json.loads(err1)["code"], "INVALID_ARGUMENT")

        # Empty TTY input without --clear
        rc2, _, err2 = self._run_main([], stdin=_FakeStdin("", is_tty=True))
        self.assertEqual(rc2, 2)
        self.assertEqual(json.loads(err2)["code"], "EMPTY_INPUT")

        # --ref with --adb is rejected
        rc3, _, err3 = self._run_main(["--adb", "--ref", "@e1", "hello"])
        self.assertEqual(rc3, 2)
        self.assertEqual(json.loads(err3)["code"], "INVALID_ARGUMENT")

    def test_subprocess_module_and_error_redaction(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("PICOCU_") and not k.startswith("PICO_TYPE_")
        }
        env["PYTHONPATH"] = str(repo_root / "src")
        bad_tok = "bad-" + "x" * 24
        env["PICOCU_TOKEN"] = bad_tok

        proc = subprocess.run(
            [sys.executable, "-m", "pico_type", "--url", self.mock.base_url, "hello"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            timeout=10,
            check=False,
        )
        self.assertEqual(proc.returncode, 1)
        stderr_text = proc.stderr.decode("utf-8", errors="replace")
        self.assertNotIn(bad_tok, stderr_text)
        err_obj = json.loads(stderr_text)
        self.assertEqual(err_obj["statusCode"], 401)
        self.assertIn("[REDACTED]", err_obj["error"])

    def test_cli_adb_mode_delegation(self) -> None:
        with mock.patch(
            "pico_type.cli.send_text_via_adb",
            return_value={"ok": True, "channel": "adb", "mode": "adb-keyboard", "detail": "ok"},
        ) as m_adb:
            rc, out, err = self._run_main(["--adb", "-s", "EMU001", "--submit", "--json", "测试"])
        self.assertEqual(rc, 0, msg=err)
        self.assertTrue(json.loads(out)["ok"])
        m_adb.assert_called_once()
        self.assertEqual(m_adb.call_args[0][0], "测试")
        self.assertEqual(m_adb.call_args[1]["serial"], "EMU001")
        self.assertTrue(m_adb.call_args[1]["submit"])


if __name__ == "__main__":
    unittest.main()
