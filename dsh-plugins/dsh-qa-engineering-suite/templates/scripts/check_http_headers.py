#!/usr/bin/env python3
"""Read-only HTTP security-header checker template (stdlib only).

Example (SEC-002 / edge header verification against a local stack):
    python check_http_headers.py --url http://127.0.0.1:5000/ --json

Checks only response headers; prints no cookies/tokens. Exit 0 = pass, 1 = failed
header policy, 2 = request/usage error.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_REQUIRED = (
    "content-security-policy",
    "x-content-type-options",
    "referrer-policy",
    "permissions-policy",
)


def _safe_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    return urllib.parse.urlunsplit((parsed.scheme, host, parsed.path, "", ""))


def check_headers(headers: dict[str, str], require: list[str]) -> list[str]:
    failures: list[str] = []
    lowered = {key.lower(): value for key, value in headers.items()}
    for name in require:
        if name.lower() not in lowered or not lowered[name.lower()].strip():
            failures.append(f"missing header: {name}")
    csp = lowered.get("content-security-policy", "")
    if csp and "unsafe-eval" in csp.lower():
        failures.append("CSP contains unsafe-eval")
    if csp and "frame-ancestors" not in csp.lower():
        frame = lowered.get("x-frame-options", "").lower()
        if frame not in ("deny", "sameorigin"):
            failures.append("frame-ancestors/X-Frame-Options missing")
    xcto = lowered.get("x-content-type-options", "").lower()
    if xcto and xcto != "nosniff":
        failures.append("x-content-type-options must be nosniff")
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check HTTP security headers on a local/test URL (read-only)")
    parser.add_argument("--url", default="http://127.0.0.1:5000/", help="URL to check")
    parser.add_argument(
        "--require",
        default=",".join(DEFAULT_REQUIRED),
        help="comma-separated headers required (default: CSP, nosniff, Referrer-Policy, Permissions-Policy)",
    )
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    required = [item.strip() for item in args.require.split(",") if item.strip()]
    request = urllib.request.Request(args.url, method="GET", headers={"User-Agent": "qa-suite-header-check/0.7"})
    try:
        with urllib.request.urlopen(request, timeout=args.timeout) as response:
            headers = {key: value for key, value in response.headers.items()}
            status = response.status
    except urllib.error.HTTPError as exc:
        headers = {key: value for key, value in exc.headers.items()}
        status = exc.code
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "url": _safe_url(args.url), "error": str(exc)}, indent=2))
        else:
            print(f"Header check error for {_safe_url(args.url)}: {exc}", file=sys.stderr)
        return 2
    failures = check_headers(headers, required)
    payload = {
        "ok": not failures,
        "url": _safe_url(args.url),
        "status": status,
        "required": required,
        "headers": {
            key: headers.get(key) or next((v for k, v in headers.items() if k.lower() == key.lower()), None)
            for key in ("content-security-policy", "x-content-type-options", "x-frame-options", "referrer-policy", "permissions-policy")
        },
        "failures": failures,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Header check {_safe_url(args.url)} status={status} ok={payload['ok']}")
        for failure in failures:
            print(f"  - {failure}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
