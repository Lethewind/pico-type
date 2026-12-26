#!/usr/bin/env python3
"""Privacy, credential, and bilingual README parity scanner for pico-type.

Exit codes:
  0: Clean (zero violations)
  1: One or more privacy/secret/parity violations found
  2: Scanner execution error
"""

from __future__ import annotations

import ipaddress
import re
import sys
from pathlib import Path
from typing import List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent

# Rules aligned with OPEN_SOURCE_CHECKLIST.md §3.2
RULES: List[Tuple[str, str, re.Pattern]] = [
    (
        "PII-01",
        "Personal home directory (Linux/macOS)",
        re.compile(r"/(?:home|Users)/(?!<user>|user/|runner/)[A-Za-z0-9._-]+"),
    ),
    (
        "PII-02",
        "Personal home directory (Windows)",
        re.compile(r"(?i)[A-Z]:\\+Users\\+(?!<user>|Public)[^\\\s\"']+"),
    ),
    (
        "PII-03",
        "Non-whitelisted IPv4 address",
        re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"),
    ),
    (
        "PII-04",
        "Email address",
        re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b"),
    ),
    (
        "PII-05",
        "Internal-style domain",
        re.compile(r"(?i)\b(?:[a-z0-9-]+\.)+(?:internal|intranet|corp|lan|local)\b"),
    ),
    (
        "PII-06",
        "Mainland China mobile phone number",
        re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    ),
    (
        "PII-07",
        "MAC address",
        re.compile(r"(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b"),
    ),
    (
        "PII-08",
        "ADB serial assignment",
        re.compile(r"(?i)\b(?:serial|device_id|android_id)\b\s*[:=]\s*[\"'][A-Z0-9:_-]{8,}[\"']"),
    ),
    (
        "SEC-01",
        "Private key block",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    ),
    (
        "SEC-02",
        "Bearer credential",
        re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{20,}=*"),
    ),
    (
        "SEC-03",
        "Platform API key / token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16})\b"),
    ),
    (
        "SEC-04",
        "Secret assignment",
        re.compile(r"(?i)\b(?:api[_-]?key|secret|token|password)\b\s*[:=]\s*[\"'][^\"'\s]{12,}[\"']"),
    ),
    (
        "SEC-05",
        "64-char hex digest or token",
        re.compile(r"\b[0-9a-f]{64}\b"),
    ),
]

ALLOWED_IPV4_NETWORKS = (
    ipaddress.ip_network("127.0.0.0/8"),      # Loopback
    ipaddress.ip_network("0.0.0.0/32"),       # Unspecified
    ipaddress.ip_network("192.0.2.0/24"),     # RFC 5737 TEST-NET-1
    ipaddress.ip_network("198.51.100.0/24"),  # RFC 5737 TEST-NET-2
    ipaddress.ip_network("203.0.113.0/24"),   # RFC 5737 TEST-NET-3
)

SKIP_DIRS = {".git", "__pycache__", ".eggs", "build", "dist", ".venv", "venv"}


def is_whitelisted_ipv4(value: str) -> bool:
    try:
        addr = ipaddress.ip_address(value)
    except ValueError:
        return False
    return any(addr in net for net in ALLOWED_IPV4_NETWORKS)


def iter_repo_files(root: Path) -> List[Path]:
    files: List[Path] = []
    for path in sorted(root.rglob("*")):
        if any(part in SKIP_DIRS or part.endswith(".egg-info") for part in path.parts):
            continue
        if path.is_file():
            files.append(path)
    return files


def scan_repository(root: Path) -> List[str]:
    violations: List[str] = []
    for file_path in iter_repo_files(root):
        rel = file_path.relative_to(root).as_posix()
        try:
            content = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(content.splitlines(), start=1):
            for rule_id, desc, pattern in RULES:
                for match in pattern.finditer(line):
                    matched = match.group(0)
                    if rule_id == "PII-03" and is_whitelisted_ipv4(matched):
                        continue
                    violations.append(f"[{rule_id}] {rel}:{lineno}: {desc} -> {matched!r}")
    return violations


def check_readme_parity(root: Path) -> List[str]:
    issues: List[str] = []
    en_path = root / "README.md"
    zh_path = root / "README.zh-CN.md"
    if not en_path.is_file():
        return ["Missing README.md"]
    if not zh_path.is_file():
        return ["Missing README.zh-CN.md"]

    en_text = en_path.read_text(encoding="utf-8")
    zh_text = zh_path.read_text(encoding="utf-8")

    if "README.zh-CN.md" not in en_text:
        issues.append("README.md must link to README.zh-CN.md")
    if "README.md" not in zh_text:
        issues.append("README.zh-CN.md must link to README.md")

    en_h2 = [line for line in en_text.splitlines() if line.startswith("## ")]
    zh_h2 = [line for line in zh_text.splitlines() if line.startswith("## ")]
    if len(en_h2) != len(zh_h2):
        issues.append(
            f"README H2 section count mismatch: README.md has {len(en_h2)}, README.zh-CN.md has {len(zh_h2)}"
        )
    return issues


def main() -> int:
    try:
        violations = scan_repository(REPO_ROOT)
        parity_issues = check_readme_parity(REPO_ROOT)
    except Exception as exc:
        print(f"ERROR: scanner failed: {exc}", file=sys.stderr)
        return 2

    all_issues = violations + parity_issues
    if all_issues:
        for item in all_issues:
            print(item, file=sys.stderr)
        print(f"\nFAILED: {len(all_issues)} issue(s) detected.", file=sys.stderr)
        return 1

    print("OK: zero privacy/secret violations and bilingual README parity verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
