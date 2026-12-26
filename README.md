# pico-type

English | [简体中文](README.zh-CN.md)

**Cross-device wireless UTF-8 / Chinese input bridge for PICO and Android XR headsets.**

Stop pecking at VR virtual keyboards. Push Chinese, Emoji, long URLs, passwords, and login codes straight from your macOS, Linux, or Windows terminal, shell pipe, or system clipboard into your headset's currently focused input field — using pure Python 3.8+ with **zero third-party dependencies**.

> **Disclaimer**: `pico-type` is an independent open-source community project. It is **not** affiliated with, endorsed by, or sponsored by PICO or Google.

## Why pico-type?

Typing Chinese characters, long OAuth URLs, or complex credentials with a VR controller laser pointer is slow and error-prone. Standard `adb shell input text` requires a USB cable and breaks on non-ASCII characters (Chinese, Japanese, Emoji).

`pico-type` solves this with two out-of-the-box channels:
- **Wireless LAN Mode (Recommended)**: Connects directly to the on-device bridge from companion project [Lethewind/picocu](https://github.com/Lethewind/picocu) over Wi-Fi/LAN for instant, full UTF-8 / Chinese / Emoji text injection.
- **Local ADB Fallback (`--adb`)**: Works even without installing the wireless bridge — automatically uses ADBKeyboard broadcast (UTF-8) when active, or falls back to `adb shell input text` for ASCII with a clear prompt to unlock wireless Chinese input via PicoCU.

## Features

- **Full UTF-8 / Chinese / Emoji support** over wireless LAN (`POST /v1/action` with automatic `/v1/type` compatibility fallback and unauthenticated `GET /v1/ping` health probe).
- **Zero third-party dependencies**: 100% Python standard library (`Python >= 3.8`).
- **Three input sources**: positional arguments, stdin pipes, and cross-platform host clipboard (`pbpaste` on macOS, `wl-paste` / `xclip` / `xsel` on Linux, PowerShell `Get-Clipboard` on Windows).
- **Field controls**: `--clear` existing text before typing, `--submit` to trigger IME Enter/Search, `--keep-newline` for multi-line payloads, and `--ping` for quick connectivity checks.
- **Pluggable relay support**: `--bridge-cmd` / `PICOCU_BRIDGE_CMD` lets you tunnel requests over custom scripts or transports without hardcoding SSH or host aliases.
- **Built-in secret protection**: automatic Bearer token redaction in all error outputs and refusal to transmit Bearer tokens over plaintext HTTP to non-private hosts.

## Quick Start

### 1. Install

```bash
pip install git+https://github.com/Lethewind/pico-type.git
```

Or install locally from a cloned checkout:

```bash
git clone https://github.com/Lethewind/pico-type.git
cd pico-type
pip install .
```

### 2. Configure Wireless LAN Mode (Recommended)

Install and enable the on-device HTTP bridge from the companion project [Lethewind/picocu](https://github.com/Lethewind/picocu), then save your headset's Bearer token to the default config directory:

```bash
mkdir -p ~/.config/pico-type
printf '%s\n' '<your-headset-token>' > ~/.config/pico-type/token
chmod 600 ~/.config/pico-type/token
```

Optional: save your default headset URL in `~/.config/pico-type/config.json` (replace `192.0.2.10` with your headset's LAN IP):

```json
{
  "url": "http://192.0.2.10:18768"
}
```

### 3. Verify & Send Your First Text

```bash
# Check bridge connectivity (unauthenticated GET /v1/ping)
pico-type --ping

# Focus any input box inside your headset, then push Chinese + Emoji + URL
pico-type "你好 PICO 🚀 https://example.com/login" --submit
```

## Usage Examples

```bash
# 1. Push Chinese text, Emoji, or a long URL directly
pico-type "搜索 4K 空间视频 🎬" --clear --submit

# 2. Push whatever is currently in your Mac/Linux/Windows clipboard
pico-type --clipboard --clear --submit

# 3. Pipe output from another command (e.g., 2FA code or token generator)
echo "https://example.com/device?code=ABCD-1234" | pico-type --submit

# 4. Override URL and token file per invocation
pico-type --url http://192.0.2.10:18768 --token-file ~/.config/pico-type/token "Hello XR"

# 5. Machine-readable JSON output for scripts
pico-type --json --clear "hello"

# 6. Local USB ADB fallback (no PicoCU bridge required for ASCII or ADBKeyboard)
pico-type --adb "https://example.com" --submit
pico-type --adb --ping
```

## Configuration

`pico-type` follows standard per-OS config locations:

| OS | Default Config Directory | Default Token Path |
|---|---|---|
| Linux / macOS | `$XDG_CONFIG_HOME/pico-type` or `~/.config/pico-type` | `~/.config/pico-type/token` |
| Windows | `%APPDATA%\pico-type` | `%APPDATA%\pico-type\token` |

Precedence (highest to lowest): **CLI flags** > **Environment variables** > **`config.json` / default token file** > **Built-in defaults**.

| Environment Variable | Alias | Description | Default |
|---|---|---|---|
| `PICOCU_URL` | `PICO_TYPE_URL` | Bridge HTTP/HTTPS base URL | `http://127.0.0.1:18765` |
| `PICOCU_TOKEN` | `PICO_TYPE_TOKEN` | Inline Bearer token | *(unset)* |
| `PICOCU_TOKEN_FILE` | `PICO_TYPE_TOKEN_FILE` | Path to Bearer token file | `~/.config/pico-type/token` |
| `PICOCU_BRIDGE_CMD` | `PICO_TYPE_BRIDGE_CMD` | Custom JSON stdin/stdout relay command | *(unset)* |
| `PICOCU_TIMEOUT` | `PICO_TYPE_TIMEOUT` | Request / ADB timeout in seconds | `15.0` |
| `PICOCU_CLIPBOARD_CMD` | `PICO_TYPE_CLIPBOARD_CMD` | Custom host clipboard reader command | *(auto-detect)* |
| `ANDROID_SERIAL` | `PICO_TYPE_ADB_SERIAL` | Target device serial for `--adb` mode | *(unset)* |

## Dual-Channel Modes

| Capability | Wireless LAN Mode (PicoCU) | Local ADB Mode (`--adb`) |
|---|---|---|
| USB cable required | No (Wi-Fi / LAN) | Yes (or wireless ADB) |
| Chinese / Japanese / Emoji | Full UTF-8 out of the box | Requires ADBKeyboard IME active; ASCII otherwise |
| Clear & Submit | Native Accessibility IME action | Broadcast (ADBKeyboard) or Android keyevents |
| Health check (`--ping`) | `GET /v1/ping` (no auth header) | `adb get-state` + ADBKeyboard detection |
| Companion dependency | [Lethewind/picocu](https://github.com/Lethewind/picocu) on headset | Local `adb` in `PATH` |

### Endpoint Compatibility

In LAN mode (`--endpoint auto`, default), `pico-type` sends `POST /v1/action` (`{"type": "set_text", ...}`) for direct compatibility with [Lethewind/picocu](https://github.com/Lethewind/picocu). If a lightweight custom bridge responds `404` to `/v1/action`, `pico-type` automatically falls back to `POST /v1/type` (`{"text": ..., "clear": ..., "submit": ...}`). You can also pin `--endpoint /v1/action` or `--endpoint /v1/type`.

## Security & Privacy

- **Automatic secret redaction**: Bearer tokens and configured secret values are scrubbed (`[REDACTED]`) from all error messages and stderr JSON output.
- **Plaintext transport guardrail**: Refuses to transmit Bearer tokens over `http://` to non-private/public hosts (`INSECURE_TOKEN_TRANSPORT`); use `https://` outside loopback/LAN.
- **Unauthenticated probe isolation**: `GET /v1/ping` never attaches an `Authorization` header, even when a token is configured.
- **Local-only operation**: Zero telemetry, zero analytics, and zero third-party packages. See [SECURITY.md](SECURITY.md) for reporting vulnerabilities.

## Development & Testing

```bash
# Run all unit tests (zero external dependencies)
PYTHONPATH=src python3 -m unittest discover -s tests -v

# Run privacy, secret, and bilingual README parity checks
python3 scripts/check_privacy.py
```

## Troubleshooting

- **Connection refused in LAN mode**: Confirm PicoCU is running on the headset, LAN mode is enabled, and both devices are on the same subnet. Run `pico-type --ping` to verify reachability.
- **`401 Unauthorized`**: Verify the token in `~/.config/pico-type/token` matches the token shown in PicoCU on the headset (no extra quotes).
- **`ADB_NON_ASCII_UNSUPPORTED` in `--adb` mode**: Android's built-in `input text` only accepts printable ASCII. Install [Lethewind/picocu](https://github.com/Lethewind/picocu) for wireless Chinese/UTF-8 input, or switch your headset IME to ADBKeyboard when using `--adb`.
- **Linux clipboard error (`CLIPBOARD_UNAVAILABLE`)**: Install `wl-clipboard` (Wayland) or `xclip`/`xsel` (X11), or pipe text via stdin (`echo "..." | pico-type`).

## Contributing & License

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

Licensed under the [MIT License](LICENSE). Copyright (c) 2026 Lethewind.

*PICO is a trademark of its respective owner. Android is a trademark of Google LLC. This project is an independent community tool with no affiliation with PICO or Google.*
