"""SSRF 防护：只允许 http/https，且解析后的每个地址都不能是内网/环回/链路本地/保留。

两个要点（鲸鲸 P815）：
1. **解析与连接是两次操作** ⇒ 解析出的 IP 要**直接用于连接**（pin_address），
   否则中间有 DNS rebinding 窗口；
2. 重定向要**逐跳**重新校验（`fetch.open_url` 每一跳都调这里）。
"""

from __future__ import annotations

import ipaddress
import socket
import urllib.parse

DENY_HOSTS = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata",
}


class SSRFBlocked(ValueError):
    """URL 不安全：拒绝发出请求。"""


def _resolve(host: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise SSRFBlocked("DNS 解析不到：" + host) from exc
    return sorted({str(info[4][0]) for info in infos})


def _is_forbidden(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
    )


def _host_and_port(url: str) -> tuple[str, int, str]:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise SSRFBlocked("只允许 http/https，收到：" + (parts.scheme or "空"))
    host = parts.hostname or ""
    if not host:
        raise SSRFBlocked("URL 里没有主机名：" + url)
    if host.lower() in DENY_HOSTS:
        raise SSRFBlocked("明确禁止的主机：" + host)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return host, port, parts.scheme


def assert_safe_url(url: str) -> None:
    """不安全就抛 SSRFBlocked；安全则静默返回。"""
    host, _, _ = _host_and_port(url)
    for ip in _resolve(host):
        if _is_forbidden(ip):
            raise SSRFBlocked("解析到内网/保留地址：" + host + " → " + ip)


def pin_address(url: str) -> str:
    """校验并返回一个可以直接连接的 IP（连接时用它，不再二次解析）。"""
    host, _, _ = _host_and_port(url)
    safe = [ip for ip in _resolve(host) if not _is_forbidden(ip)]
    if not safe:
        raise SSRFBlocked("没有可用的公网地址：" + host)
    return safe[0]
