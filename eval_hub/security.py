from __future__ import annotations

import ipaddress
import socket
from typing import Any
from urllib.parse import urlparse

import httpx


class SSRFBlockedError(ValueError):
    """Raised when an outbound HTTP request targets a blocked internal/metadata host."""


_METADATA_IPS = {
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("169.254.170.2"),
    ipaddress.ip_address("100.100.100.200"),  # Alibaba Cloud metadata
    ipaddress.ip_address("fd00:ec2::254"),
}


def _is_blocked_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip_obj in _METADATA_IPS:
        return True
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_outbound_url(
    url: str,
    *,
    allowed_hosts: tuple[str, ...] = (),
    allow_private: bool = False,
) -> str:
    """Validate an outbound URL against SSRF rules (scheme, metadata IPs, private/loopback ranges)."""
    clean = (url or "").strip()
    if not clean:
        raise SSRFBlockedError("Outbound URL cannot be empty")
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https"):
        raise SSRFBlockedError(f"Unsupported URL scheme '{parsed.scheme}': only http/https allowed")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise SSRFBlockedError("Outbound URL is missing hostname")

    allow_set = {h.strip().lower() for h in allowed_hosts if h.strip()}
    if host in allow_set:
        return clean

    # Check direct IP literal first
    try:
        ip_lit = ipaddress.ip_address(host)
        if ip_lit in _METADATA_IPS:
            raise SSRFBlockedError(f"Blocked cloud metadata endpoint: {host}")
        if not allow_private and _is_blocked_ip(ip_lit):
            raise SSRFBlockedError(
                f"Blocked private/loopback IP '{host}'. Configure EVAL_HUB_ALLOWED_HOSTS to allow explicitly."
            )
        return clean
    except ValueError:
        pass

    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        if not allow_private:
            raise SSRFBlockedError(
                f"Blocked local hostname '{host}'. Configure EVAL_HUB_ALLOWED_HOSTS to allow explicitly."
            )
        return clean

    # Resolve DNS to prevent DNS-rebinding / private-IP A/AAAA records
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except OSError:
        # Unresolvable external hostnames will fail at connect time; allow caller to get clear transport error
        return clean

    for info in infos:
        sockaddr = info[4]
        raw_ip = sockaddr[0]
        try:
            ip_obj = ipaddress.ip_address(raw_ip)
        except ValueError:
            continue
        if ip_obj in _METADATA_IPS:
            raise SSRFBlockedError(f"Host '{host}' resolved to blocked cloud metadata IP {raw_ip}")
        if not allow_private and _is_blocked_ip(ip_obj):
            raise SSRFBlockedError(
                f"Host '{host}' resolved to blocked private/loopback IP {raw_ip}. "
                "Configure EVAL_HUB_ALLOWED_HOSTS to allow explicitly."
            )
    return clean


def make_ssrf_safe_client(
    *,
    timeout: float = 30.0,
    allowed_hosts: tuple[str, ...] = (),
    allow_private: bool = False,
    max_redirects: int = 3,
) -> httpx.AsyncClient:
    """Create an httpx.AsyncClient that validates every request & redirect target against SSRF."""

    async def _check_request(request: httpx.Request) -> None:
        validate_outbound_url(
            str(request.url),
            allowed_hosts=allowed_hosts,
            allow_private=allow_private,
        )

    return httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=max_redirects > 0,
        max_redirects=max_redirects,
        event_hooks={"request": [_check_request]},
    )


_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize Excel / Google Sheets CSV formula injection (DDE/Formula)."""
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in _CSV_FORMULA_PREFIXES:
        return f"'{text}"
    return text
