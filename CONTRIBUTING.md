# Contributing to pico-type

Thank you for your interest in contributing to `pico-type`!

## Guiding Principles

- **Zero third-party dependencies**: Keep runtime code 100% Python standard library (`>= 3.8`).
- **Cross-platform by default**: Support macOS, Linux (Wayland/X11), and Windows without hardcoded paths or user-specific config.
- **Privacy & security first**: Never commit personal paths, private/internal IPs, device serials, emails, or tokens.

## Development Setup

```bash
git clone https://github.com/Lethewind/pico-type.git
cd pico-type
pip install -e .
```

## Running Checks Before Opening a PR

1. Run the full unit test suite:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

2. Run the built-in privacy, secret, and bilingual README parity check:

```bash
python3 scripts/check_privacy.py
```

3. Keep `README.md` and `README.zh-CN.md` synchronized when adding CLI flags or changing behavior.

## Pull Request Guidelines

- Keep PRs focused and include unit tests for new behavior or bug fixes.
- Use RFC 5737 documentation IPs (`192.0.2.x`, `198.51.100.x`, `203.0.113.x`) or loopback (`127.0.0.1`) in tests and documentation.
- Do not introduce external runtime dependencies in `pyproject.toml`.

## License

By submitting a pull request, you agree that your contributions will be licensed under the project's [MIT License](LICENSE).
