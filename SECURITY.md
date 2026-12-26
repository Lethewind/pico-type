# Security Policy

## Supported Versions

| Version | Supported |
|---|---|
| `0.1.x` | Yes |

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Report vulnerabilities privately through GitHub Security Advisories:
- https://github.com/Lethewind/pico-type/security/advisories/new

Include reproduction steps, affected version, and impact assessment. You can expect an initial acknowledgment within 72 hours.

## Security Model & Best Practices

1. **Trusted LAN Only for Plaintext HTTP**:
   - `pico-type` refuses to send Bearer tokens over plaintext `http://` to non-private/public hosts (`INSECURE_TOKEN_TRANSPORT`).
   - Only use plaintext `http://` on a trusted private LAN or loopback (`127.0.0.1`). Use `https://` for untrusted networks.
2. **Protect Your Token File**:
   - Store your Bearer token in `~/.config/pico-type/token` with owner-only permissions (`chmod 600 ~/.config/pico-type/token`) instead of passing tokens on the command line or committing `.token` files.
3. **Automatic Secret Redaction**:
   - `pico-type` automatically scrubs `Bearer <token>` strings and configured token values from error messages and stderr output.
   - `GET /v1/ping` health probes never attach an `Authorization` header.
4. **No Telemetry**:
   - `pico-type` is pure Python with zero third-party dependencies and makes no outbound network requests other than to the bridge URL you configure.
