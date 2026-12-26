"""Tests for repository privacy, credential scanning, and bilingual README parity."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_privacy_module():
    script_path = REPO_ROOT / "scripts" / "check_privacy.py"
    spec = importlib.util.spec_from_file_location("check_privacy", str(script_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestPrivacyAndDocs(unittest.TestCase):
    def test_repository_passes_all_privacy_and_parity_checks(self) -> None:
        mod = _load_privacy_module()
        violations = mod.scan_repository(REPO_ROOT)
        self.assertEqual(violations, [], msg="\n".join(violations))

        parity = mod.check_readme_parity(REPO_ROOT)
        self.assertEqual(parity, [], msg="\n".join(parity))

    def test_scanner_detects_violations_and_whitelists_rfc5737(self) -> None:
        mod = _load_privacy_module()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Clean RFC 5737 & loopback file
            (root / "clean.txt").write_text(
                "http://127.0.0.1:18765 http://192.0.2.10:18768 http://198.51.100.5 http://203.0.113.9\n",
                encoding="utf-8",
            )
            self.assertEqual(mod.scan_repository(root), [])

            # Synthetic violating strings constructed dynamically so test source stays clean
            bad_ip = ".".join(["192", "168", "1", "55"])
            bad_home = "/" + "home" + "/" + "alice"
            bad_bearer = "Bearer " + "A" * 24
            (root / "dirty.txt").write_text(
                f"{bad_ip}\n{bad_home}\n{bad_bearer}\n",
                encoding="utf-8",
            )
            hits = mod.scan_repository(root)
            rule_ids = {h.split("]", 1)[0].lstrip("[") for h in hits}
            self.assertIn("PII-01", rule_ids)
            self.assertIn("PII-03", rule_ids)
            self.assertIn("SEC-02", rule_ids)


if __name__ == "__main__":
    unittest.main()
