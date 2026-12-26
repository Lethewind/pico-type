"""Tests for cross-platform configuration and token resolution."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from pico_type.config import (
    DEFAULT_PICOCU_URL,
    default_config_dir,
    default_token_file,
    resolve_config,
)


class TestConfig(unittest.TestCase):
    def test_default_config_dir_linux_xdg(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            xdg = Path(td) / "xdg-cfg"
            home = Path(td) / "fake-home"
            d1 = default_config_dir(system_name="Linux", env={"XDG_CONFIG_HOME": str(xdg)}, home_dir=home)
            self.assertEqual(d1, xdg / "pico-type")

            d2 = default_config_dir(system_name="Linux", env={}, home_dir=home)
            self.assertEqual(d2, home / ".config" / "pico-type")
            self.assertEqual(
                default_token_file(system_name="Linux", env={}, home_dir=home),
                home / ".config" / "pico-type" / "token",
            )

    def test_default_config_dir_darwin_and_windows(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "fake-home"
            appdata = Path(td) / "AppData" / "Roaming"

            d_mac = default_config_dir(system_name="Darwin", env={}, home_dir=home)
            self.assertEqual(d_mac, home / ".config" / "pico-type")

            d_win = default_config_dir(system_name="Windows", env={"APPDATA": str(appdata)}, home_dir=home)
            self.assertEqual(d_win, appdata / "pico-type")

            d_win_fallback = default_config_dir(system_name="Windows", env={}, home_dir=home)
            self.assertEqual(d_win_fallback, home / ".config" / "pico-type")

    def test_precedence_cli_env_file_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "fake-home"
            cfg_dir = home / ".config" / "pico-type"
            cfg_dir.mkdir(parents=True)
            tok_path = cfg_dir / "token"
            tok_path.write_text("file-tok\n", encoding="utf-8")
            (cfg_dir / "config.json").write_text(
                json.dumps(
                    {
                        "url": "http://192.0.2.10:18768",
                        "timeout": 9.5,
                        "endpoint": "/v1/type",
                        "adb_serial": "EMU001",
                    }
                ),
                encoding="utf-8",
            )

            # 1. File defaults + auto-discovered ~/.config/pico-type/token
            cfg1 = resolve_config(system_name="Linux", env={}, home_dir=home)
            self.assertEqual(cfg1.url, "http://192.0.2.10:18768")
            self.assertEqual(cfg1.token_file, str(tok_path))
            self.assertFalse(cfg1.token_file_explicit)
            self.assertEqual(cfg1.timeout, 9.5)
            self.assertEqual(cfg1.endpoint, "/v1/type")
            self.assertEqual(cfg1.adb_serial, "EMU001")

            # 2. Environment overrides file config
            cfg2 = resolve_config(
                system_name="Linux",
                env={
                    "PICOCU_URL": "http://192.0.2.20:18768",
                    "PICOCU_TIMEOUT": "12",
                    "ANDROID_SERIAL": "EMU002",
                },
                home_dir=home,
            )
            self.assertEqual(cfg2.url, "http://192.0.2.20:18768")
            self.assertEqual(cfg2.timeout, 12.0)
            self.assertEqual(cfg2.adb_serial, "EMU002")

            # 3. CLI overrides environment
            cfg3 = resolve_config(
                url="http://127.0.0.1:18765",
                timeout=3.0,
                adb_serial="EMU003",
                system_name="Linux",
                env={"PICOCU_URL": "http://192.0.2.20:18768"},
                home_dir=home,
            )
            self.assertEqual(cfg3.url, "http://127.0.0.1:18765")
            self.assertEqual(cfg3.timeout, 3.0)
            self.assertEqual(cfg3.adb_serial, "EMU003")

    def test_missing_config_uses_builtin_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "empty-home"
            cfg = resolve_config(system_name="Linux", env={}, home_dir=home)
            self.assertEqual(cfg.url, DEFAULT_PICOCU_URL)
            self.assertIsNone(cfg.token)
            self.assertIsNone(cfg.token_file)
            self.assertEqual(cfg.endpoint, "auto")
            self.assertEqual(cfg.adb_bin, "adb")

    def test_invalid_config_json_and_timeout_raise(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bad_cfg = Path(td) / "config.json"
            bad_cfg.write_text("{not-json", encoding="utf-8")
            with self.assertRaises(ValueError):
                resolve_config(config_file=bad_cfg, env={})

            with self.assertRaises(ValueError):
                resolve_config(env={"PICOCU_TIMEOUT": "not-a-number"}, home_dir=Path(td))


if __name__ == "__main__":
    unittest.main()
