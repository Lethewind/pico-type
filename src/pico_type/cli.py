"""Command-line interface for pico-type."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Callable, Optional, Sequence, Tuple

from .adb import adb_ping, send_text_via_adb
from .client import PicoTypeClient, PicoTypeError, PicoTypeValidationError
from .clipboard import read_clipboard
from .config import DEFAULT_PICOCU_URL, resolve_config


def _strip_single_trailing_newline(text: str) -> str:
    if text.endswith("\r\n"):
        return text[:-2]
    if text.endswith("\n"):
        return text[:-1]
    return text


def resolve_input_text(
    args: argparse.Namespace,
    *,
    stdin: Optional[object] = None,
    clipboard_reader: Callable[[], str] = read_clipboard,
) -> Tuple[str, str]:
    """Resolve input text and source label ('arg', 'stdin', or 'clipboard')."""
    if args.clipboard and args.text:
        raise PicoTypeValidationError(
            "Cannot combine positional text arguments with --clipboard",
            code="INVALID_ARGUMENT",
        )

    if args.clipboard:
        raw = clipboard_reader()
        text = raw if args.keep_newline else _strip_single_trailing_newline(raw)
        source = "clipboard"
    elif args.text:
        text = " ".join(args.text)
        source = "arg"
    else:
        in_stream = stdin if stdin is not None else sys.stdin
        is_tty = getattr(in_stream, "isatty", lambda: True)()
        if is_tty:
            if args.clear:
                return "", "clear"
            raise PicoTypeValidationError(
                "No input provided. Pass text as an argument, pipe via stdin, or use --clipboard.",
                code="EMPTY_INPUT",
            )
        raw = in_stream.read()  # type: ignore[attr-defined]
        text = raw if args.keep_newline else _strip_single_trailing_newline(raw)
        source = "stdin"

    if not text and not args.clear:
        raise PicoTypeValidationError(
            f"Input from {source} is empty (use --clear if you intend to clear the field)",
            code="EMPTY_INPUT",
        )
    return text, source


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pico-type",
        description=(
            "Push UTF-8 / Chinese text, Emoji, long URLs, or clipboard content "
            "into a PICO / Android XR headset's currently focused input field."
        ),
    )
    parser.add_argument(
        "text",
        nargs="*",
        help="Text to send (omit to read from stdin, or pass --clipboard)",
    )
    parser.add_argument(
        "-c",
        "--clipboard",
        action="store_true",
        help="Read text from the host clipboard (pbpaste / wl-paste / xclip / xsel / powershell)",
    )
    parser.add_argument(
        "--clear",
        action="store_true",
        help="Clear existing content in the headset input field before typing",
    )
    parser.add_argument(
        "--submit",
        action="store_true",
        help="Trigger IME enter/submit after injecting text",
    )
    parser.add_argument(
        "--ping",
        action="store_true",
        help="Check connectivity to the headset bridge (LAN GET /v1/ping or ADB get-state)",
    )
    parser.add_argument(
        "--ref",
        help="Optional @ref node handle (LAN mode only; defaults to the headset's focused input)",
    )
    parser.add_argument(
        "--snapshot-id",
        type=int,
        default=None,
        help="Snapshot ID corresponding to --ref (required when targeting by --ref)",
    )
    parser.add_argument(
        "--url",
        help=f"PicoCU HTTP/HTTPS base URL (overrides PICOCU_URL, default: {DEFAULT_PICOCU_URL})",
    )
    parser.add_argument(
        "--token-file",
        help="Path to Bearer token file (overrides PICOCU_TOKEN_FILE; default: ~/.config/pico-type/token)",
    )
    parser.add_argument(
        "--bridge-cmd",
        help="Optional pluggable bridge command (overrides PICOCU_BRIDGE_CMD)",
    )
    parser.add_argument(
        "--endpoint",
        choices=("auto", "/v1/action", "/v1/type"),
        default=None,
        help="LAN type endpoint strategy (default: auto = /v1/action with 404 fallback to /v1/type)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        help="Request or ADB timeout in seconds (overrides PICOCU_TIMEOUT)",
    )
    parser.add_argument(
        "--insecure-tls",
        action="store_true",
        help="Disable TLS certificate verification for self-signed HTTPS LAN bridges",
    )
    parser.add_argument(
        "--adb",
        action="store_true",
        help="Use local ADB fallback instead of wireless LAN HTTP bridge",
    )
    parser.add_argument(
        "-s",
        "--serial",
        help="Target ADB device serial (used with --adb, overrides ANDROID_SERIAL)",
    )
    parser.add_argument(
        "--adb-bin",
        help="Path to adb executable (used with --adb, default: adb)",
    )
    parser.add_argument(
        "--keep-newline",
        action="store_true",
        help="Preserve trailing newline when reading from stdin or clipboard",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON response to stdout",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Suppress stdout output on success",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="store_true",
        help="Print pico-type version and exit",
    )
    return parser


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    stdin: Optional[object] = None,
    clipboard_reader: Callable[[], str] = read_clipboard,
) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.version:
        from . import __version__

        print(f"pico-type {__version__}")
        return 0

    try:
        cfg = resolve_config(
            url=args.url,
            token_file=args.token_file,
            bridge_cmd=args.bridge_cmd,
            timeout=args.timeout,
            insecure_tls=True if args.insecure_tls else None,
            endpoint=args.endpoint,
            adb_serial=args.serial,
            adb_bin=args.adb_bin,
        )
    except ValueError as exc:
        err = PicoTypeValidationError(str(exc), code="INVALID_CONFIG")
        print(json.dumps(err.to_dict(), ensure_ascii=False), file=sys.stderr)
        return 2

    if args.ping:
        try:
            if args.adb:
                resp = adb_ping(
                    adb_bin=cfg.adb_bin,
                    serial=cfg.adb_serial,
                    timeout=cfg.timeout or 15.0,
                )
            else:
                client = PicoTypeClient(
                    base_url=cfg.url,
                    token=cfg.token,
                    token_file=cfg.token_file,
                    bridge_cmd=cfg.bridge_cmd,
                    timeout=cfg.timeout,
                    insecure_tls=cfg.insecure_tls,
                    endpoint=cfg.endpoint,
                )
                resp = client.ping()
        except PicoTypeError as exc:
            print(json.dumps(exc.to_dict(), ensure_ascii=False), file=sys.stderr)
            return 1
        except Exception as exc:
            print(
                json.dumps({"ok": False, "code": "INTERNAL_ERROR", "error": type(exc).__name__}, ensure_ascii=False),
                file=sys.stderr,
            )
            return 1

        ok = bool(resp.get("ok", True))
        if not args.quiet:
            if args.json:
                print(json.dumps(resp, ensure_ascii=False, indent=2))
            else:
                channel = "ADB" if args.adb else f"LAN ({cfg.url})"
                print(f"OK: {channel} reachable" if ok else f"Failed: {channel} unreachable")
        return 0 if ok else 1

    try:
        text, source = resolve_input_text(args, stdin=stdin, clipboard_reader=clipboard_reader)
    except PicoTypeError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False), file=sys.stderr)
        return 2
    except Exception as exc:
        print(
            json.dumps({"ok": False, "code": "INTERNAL_ERROR", "error": type(exc).__name__}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2

    try:
        if args.adb:
            if args.ref is not None or args.snapshot_id is not None:
                raise PicoTypeValidationError(
                    "--ref and --snapshot-id are only supported in LAN mode (not --adb)",
                    code="INVALID_ARGUMENT",
                )
            resp = send_text_via_adb(
                text,
                clear=bool(args.clear),
                submit=bool(args.submit),
                adb_bin=cfg.adb_bin,
                serial=cfg.adb_serial,
                timeout=cfg.timeout or 15.0,
            )
        else:
            client = PicoTypeClient(
                base_url=cfg.url,
                token=cfg.token,
                token_file=cfg.token_file,
                bridge_cmd=cfg.bridge_cmd,
                timeout=cfg.timeout,
                insecure_tls=cfg.insecure_tls,
                endpoint=cfg.endpoint,
            )
            resp = client.type_text(
                text,
                ref=args.ref,
                snapshot_id=args.snapshot_id,
                clear=bool(args.clear),
                submit=bool(args.submit),
            )
    except PicoTypeValidationError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False), file=sys.stderr)
        return 2 if exc.status_code is None else 1
    except PicoTypeError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False), file=sys.stderr)
        return 1
    except Exception as exc:
        print(
            json.dumps({"ok": False, "code": "INTERNAL_ERROR", "error": type(exc).__name__}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 1

    ok = bool(resp.get("ok", True))
    if not args.quiet:
        if args.json:
            out = dict(resp)
            out.setdefault("source", source)
            out.setdefault("chars", len(text))
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            status_word = "Sent" if ok else "Failed"
            detail = resp.get("detail") or ""
            suffix = f" ({detail})" if detail else ""
            print(f"{status_word} {len(text)} chars from {source}{suffix}")
            if resp.get("hint"):
                print(resp["hint"], file=sys.stderr)

    return 0 if ok else 1


def main_entry() -> None:
    """Console script entry point for pyproject.toml."""
    raise SystemExit(main())
