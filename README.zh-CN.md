# pico-type

[English](README.md) | 简体中文

**面向 PICO / Android XR 头显的跨设备无线中文输入桥。**

告别在 VR 虚拟键盘上一个字一个字戳字母。从 macOS、Linux 或 Windows 的终端命令、管道或系统剪贴板，一键把中文、Emoji、长 URL、登录验证码推送到头显当前获得焦点的输入框——纯 Python 3.8+ 实现，**零第三方依赖**。

> **免责声明**：`pico-type` 为独立开源社区项目，与 PICO 及 Google **无任何隶属、背书或赞助关系**。

## 为什么需要 pico-type？

戴着头显用手柄射线敲中文、超长 OAuth 链接或复杂密码非常低效；而常规 `adb shell input text` 既需要连接 USB，又不支持中文与 Emoji 等非 ASCII 字符。

`pico-type` 提供即装即用的双通道输入能力：
- **无线 LAN 模式（推荐）**：直连关联项目 [Lethewind/picocu](https://github.com/Lethewind/picocu) 的端侧桥接服务，通过局域网无线推送完整 UTF-8 / 中文 / Emoji，无需数据线。
- **本机 ADB 兜底模式（`--adb`）**：尚未安装无线桥时，也能直接走本机 `adb` 输入——自动检测头显是否启用 ADBKeyboard（支持广播发送中文/UTF-8），否则回退到 `adb shell input text` 发送 ASCII，并清晰提示如何安装 PicoCU 解锁无线中文输入。

## 核心特性

- **完整中文 / Emoji / UTF-8 支持**：无线 LAN 模式默认对接 PicoCU `POST /v1/action`（并自动兼容轻量级 `/v1/type` 桥接服务），支持免鉴权 `GET /v1/ping` 连通性探活。
- **零第三方依赖**：100% Python 标准库（`Python >= 3.8`），开箱即用。
- **三种输入来源**：位置参数、stdin 管道、跨平台剪贴板（macOS `pbpaste`、Linux `wl-paste` / `xclip` / `xsel`、Windows PowerShell `Get-Clipboard`）。
- **常用输入控制**：`--clear` 先清空再输入、`--submit` 自动触发回车/搜索、`--keep-newline` 保留尾随换行、`--ping` 快速检查连通性。
- **可插拔桥接命令**：支持 `--bridge-cmd` / `PICOCU_BRIDGE_CMD` 自定义 JSON 标准输入/输出中继脚本，不硬编码任何私有 SSH 别名或本地路径。
- **默认安全脱敏**：错误信息自动抹除 Bearer Token 凭证，禁止通过明文 HTTP 向非私有/公网主机发送 Bearer Token。

## 快速开始

### 1. 安装

```bash
pip install git+https://github.com/Lethewind/pico-type.git
```

或从本地克隆目录安装：

```bash
git clone https://github.com/Lethewind/pico-type.git
cd pico-type
pip install .
```

### 2. 配置无线 LAN 模式（推荐）

在头显安装并开启关联项目 [Lethewind/picocu](https://github.com/Lethewind/picocu) 的端侧服务后，将配对 Token 保存到默认配置目录：

```bash
mkdir -p ~/.config/pico-type
printf '%s\n' '<your-headset-token>' > ~/.config/pico-type/token
chmod 600 ~/.config/pico-type/token
```

可选：在 `~/.config/pico-type/config.json` 中保存默认头显地址（将示例地址 `192.0.2.10` 替换为你头显的实际局域网 IP）：

```json
{
  "url": "http://192.0.2.10:18768"
}
```

### 3. 连通性探测与首次输入

```bash
# 检查无线桥连通性（免鉴权 GET /v1/ping）
pico-type --ping

# 在头显里点中任意输入框，即可一键推送中文、Emoji 与长链接
pico-type "你好 PICO 🚀 https://example.com/login" --submit
```

## 使用示例

```bash
# 1. 直接发送中文、Emoji 或长链接
pico-type "搜索 4K 空间视频 🎬" --clear --submit

# 2. 一键推送电脑剪贴板内容到头显（并清空原内容、自动提交）
pico-type --clipboard --clear --submit

# 3. 通过 stdin 管道推送（如验证码、登录链接）
echo "https://example.com/device?code=ABCD-1234" | pico-type --submit

# 4. 单次命令覆盖目标地址与 Token 文件
pico-type --url http://192.0.2.10:18768 --token-file ~/.config/pico-type/token "你好 XR"

# 5. 输出结构化 JSON 便于脚本集成
pico-type --json --clear "hello"

# 6. 本机 ADB 兜底模式（未装无线桥时也能传 ASCII 或配合 ADBKeyboard 传中文）
pico-type --adb "https://example.com" --submit
pico-type --adb --ping
```

## 配置与环境变量

`pico-type` 默认遵循各操作系统的标准配置目录规范：

| 操作系统 | 默认配置目录 | 默认 Token 文件路径 |
|---|---|---|
| Linux / macOS | `$XDG_CONFIG_HOME/pico-type` 或 `~/.config/pico-type` | `~/.config/pico-type/token` |
| Windows | `%APPDATA%\pico-type` | `%APPDATA%\pico-type\token` |

配置优先级（从高到低）：**CLI 参数** > **环境变量** > **`config.json` / 默认 Token 文件** > **内置默认值**。

| 环境变量 | 别名 | 说明 | 默认值 |
|---|---|---|---|
| `PICOCU_URL` | `PICO_TYPE_URL` | 桥接服务 HTTP/HTTPS 基础地址 | `http://127.0.0.1:18765` |
| `PICOCU_TOKEN` | `PICO_TYPE_TOKEN` | 直接传入 Bearer Token | *(未设置)* |
| `PICOCU_TOKEN_FILE` | `PICO_TYPE_TOKEN_FILE` | Bearer Token 文件路径 | `~/.config/pico-type/token` |
| `PICOCU_BRIDGE_CMD` | `PICO_TYPE_BRIDGE_CMD` | 自定义 JSON stdin/stdout 中继命令 | *(未设置)* |
| `PICOCU_TIMEOUT` | `PICO_TYPE_TIMEOUT` | 请求或 ADB 超时秒数 | `15.0` |
| `PICOCU_CLIPBOARD_CMD` | `PICO_TYPE_CLIPBOARD_CMD` | 自定义宿主机剪贴板读取命令 | *(自动探测)* |
| `ANDROID_SERIAL` | `PICO_TYPE_ADB_SERIAL` | `--adb` 模式下的目标设备序列号 | *(未设置)* |

## 双通道模式（LAN 与 ADB）

| 能力对比 | 无线 LAN 模式（PicoCU） | 本机 ADB 兜底模式（`--adb`） |
|---|---|---|
| 是否需要 USB 线 | 否（Wi-Fi / 局域网直连） | 是（或无线 ADB） |
| 中文 / 日文 / Emoji | 原生完整 UTF-8 开箱即用 | 启用 ADBKeyboard 时支持中文；否则仅限 ASCII |
| 清空与提交 | 原生无障碍/IME 操作 | ADBKeyboard 广播或 Android 键码 |
| 连通性检测（`--ping`） | `GET /v1/ping`（不带鉴权头） | `adb get-state` + ADBKeyboard 检测 |
| 端侧依赖 | 头显安装 [Lethewind/picocu](https://github.com/Lethewind/picocu) | 本机 `PATH` 中存在 `adb` |

### 接口兼容说明

无线 LAN 模式默认使用 `--endpoint auto`：优先请求 [Lethewind/picocu](https://github.com/Lethewind/picocu) 的标准 `POST /v1/action`（`{"type": "set_text", ...}`）；若对接仅实现 `POST /v1/type` 的轻量自定义桥并返回 `404`，将自动无缝回退到 `POST /v1/type`（`{"text": ..., "clear": ..., "submit": ...}`）。也可通过 `--endpoint /v1/action` 或 `--endpoint /v1/type` 显式指定。

## 安全与隐私

- **错误自动脱敏**：所有错误信息和 stderr JSON 输出会自动将 Bearer 凭证及已配置 Token 替换为 `[REDACTED]`。
- **明文传输护栏**：拒绝通过明文 `http://` 向非私有/公网地址发送 Bearer Token（`INSECURE_TOKEN_TRANSPORT`）；跨网段请使用 `https://`。
- **探活接口隔离**：`GET /v1/ping` 强制不附带 `Authorization` 请求头，避免探活泄露凭证。
- **纯本地零遥测**：无任何第三方依赖、无埋点、无外联。漏洞报告流程详见 [SECURITY.md](SECURITY.md)。

## 开发与测试

```bash
# 运行全部单元测试（零外部依赖）
PYTHONPATH=src python3 -m unittest discover -s tests -v

# 运行隐私/凭证正则扫描与双语 README 一致性检查
python3 scripts/check_privacy.py
```

## 故障排查

- **LAN 模式提示连接失败**：确认头显端 PicoCU 服务已启动、LAN 监听已开启，且电脑与头显在同一局域网内；可先运行 `pico-type --ping` 排查连通性。
- **返回 `401 Unauthorized`**：检查 `~/.config/pico-type/token` 中的 Token 是否与头显端一致（不要包含多余引号或空格）。
- **`--adb` 模式报错 `ADB_NON_ASCII_UNSUPPORTED`**：Android 原生 `input text` 仅支持可打印 ASCII。建议安装 [Lethewind/picocu](https://github.com/Lethewind/picocu) 解锁无线中文输入，或在头显切换为 ADBKeyboard 输入法后再使用 `--adb`。
- **Linux 剪贴板不可用（`CLIPBOARD_UNAVAILABLE`）**：Wayland 请安装 `wl-clipboard`，X11 请安装 `xclip` 或 `xsel`，或者直接用 stdin 管道传文本（`echo "..." | pico-type`）。

## 贡献与许可证

欢迎提交 Issue 和 Pull Request！参与贡献前请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。

本项目基于 [MIT License](LICENSE) 开源。Copyright (c) 2026 Lethewind.

*PICO 为其各自权利人的商标，Android 为 Google LLC 的商标。本项目为独立社区开源工具，与 PICO 或 Google 无隶属关系。*
