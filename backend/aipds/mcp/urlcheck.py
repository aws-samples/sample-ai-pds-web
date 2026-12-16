"""The URL an admin may register as an MCP server.

The backend calls this URL with a user's token, so a bad value turns the admin screen into a
request forwarder: an internal address (the instance metadata service, a loopback port such as
the credentials server) must never be reachable. The check runs when the URL is saved and again
before each connection (mcp/client.py), because a name can resolve differently later.
"""
from __future__ import annotations

import ipaddress
import socket
from typing import Callable
from urllib.parse import urlsplit, urlunsplit

#: Resolver, swappable in tests. Returns every address the host resolves to.
Resolver = Callable[[str, int], list[str]]


class UrlRejected(ValueError):
    """The URL is not acceptable. The message is shown to the admin as is."""


def _system_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def _blocked(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    # `not is_global` also covers shared address space (100.64.0.0/10, carrier-grade NAT), which
    # is_private does not; the explicit checks stay for readers.
    return (not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def check_url(url: str, *, resolver: Resolver | None = None) -> str:
    """The normalized URL, or UrlRejected. https only, no credentials in the URL, a host name
    that resolves only to public addresses."""
    raw = (url or "").strip()
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise UrlRejected("not a valid URL") from exc
    if parts.scheme != "https":
        raise UrlRejected("the URL must start with https://")
    if parts.username or parts.password:
        raise UrlRejected("the URL must not carry a user name or password")
    host = parts.hostname
    if not host:
        raise UrlRejected("the URL has no host")
    if parts.fragment:
        raise UrlRejected("the URL must not have a #fragment")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise UrlRejected("use the server's host name, not an IP address")
    try:
        addresses = (resolver or _system_resolver)(host, port or 443)
    except OSError as exc:
        raise UrlRejected(f"the host {host} could not be resolved") from exc
    if not addresses:
        raise UrlRejected(f"the host {host} could not be resolved")
    if any(_blocked(a) for a in addresses):
        raise UrlRejected(f"the host {host} resolves to a private or reserved address")
    netloc = host if port in (None, 443) else f"{host}:{port}"
    return urlunsplit(("https", netloc, parts.path or "/", parts.query, ""))
