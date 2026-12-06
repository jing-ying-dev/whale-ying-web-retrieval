"""已知 URL 的正文补全（规格 §2.3 / §2.4 / §2.5）。

写死在代码里的限制：
- **每一跳都过 SSRF**，连接直接用已解析的 IP（防 DNS rebinding）；
- **robots 按 RFC 9309 三态**：200 解析规则 / 4xx 放行 / **5xx、超时、DNS 失败 = 完全禁止**
  （24h 后重试，30 天内不退让）；判定**落盘**（不是只在内存里）；
- `fail_open` 默认 false，打开必须给 reason；
- PDF / 需要 JS 渲染的页面**明确拒绝**；
- 最多跟 5 跳重定向。

v0 的默认管道**不调用**这里；它是给「已有一个确切 URL」用的。
"""

from __future__ import annotations

import http.client
import json
import os
import re
import socket
import time
import urllib.parse
import urllib.robotparser
from pathlib import Path

from .http import UA, ssl_context
from .ssrf import SSRFBlocked, _host_and_port, assert_safe_url, pin_address

REDIRECT_CODES = {301, 302, 303, 307, 308}
MAX_REDIRECTS = 5
ROBOTS_TTL = 24 * 3600
ROBOTS_MAX_DENY = 30 * 24 * 3600
ROBOTS_MAX_BYTES = 500 * 1024
MAX_BODY = 2 * 1024 * 1024
STATE_ENV = "WHALE_RETRIEVAL_STATE"

_SCRIPT = re.compile(r"<script.*?</script>|<style.*?</style>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")


class UnsupportedContent(ValueError):
    """PDF / JS 渲染 / 非文本 —— v0 明确不支持。"""


class RobotsDisallowed(ValueError):
    """robots 三态判定为禁止（或 robots 不可达）。"""


class TooManyRedirects(RuntimeError):
    """重定向超过 5 跳。"""


class _PinnedHTTPS(http.client.HTTPSConnection):
    """连到已解析的 IP，SNI / 证书仍按原主机名校验。"""

    def __init__(self, host: str, port: int, ip: str, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout, context=ssl_context())
        self._ip = ip

    def connect(self) -> None:
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, ip: str, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


def _default_transport(scheme: str, host: str, port: int, ip: str, path: str,
                       headers: dict, timeout: float):
    """真实连接。测试可注入同签名的假 transport —— 但 SSRF 校验在它之前就做了。"""
    cls = _PinnedHTTPS if scheme == "https" else _PinnedHTTP
    conn = cls(host, port, ip, timeout)
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        status = resp.status
        response_headers = {key.lower(): value for key, value in resp.getheaders()}
        body = resp.read(MAX_BODY)
    finally:
        conn.close()
    return status, response_headers, body


def _open_once(url: str, timeout: float, transport):
    host, port, scheme = _host_and_port(url)
    ip = pin_address(url)  # 校验 + pin；注入 transport 也绕不过这里
    parts = urllib.parse.urlsplit(url)
    path = (parts.path or "/") + (("?" + parts.query) if parts.query else "")
    headers = {"User-Agent": UA, "Host": host, "Accept": "text/html,text/plain"}
    return transport(scheme, host, port, ip, path, headers, timeout)


def open_url(url: str, *, timeout: float = 10.0, transport=None):
    """逐跳校验的 GET：每一跳都重新过 SSRF 与 pin，最多 5 跳。"""
    transport = transport or _default_transport
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        status, headers, body = _open_once(current, timeout, transport)
        if status in REDIRECT_CODES:
            location = headers.get("location") or ""
            if not location:
                raise UnsupportedContent("重定向没有 Location：" + current)
            current = urllib.parse.urljoin(current, location)
            continue
        return current, status, headers, body
    raise TooManyRedirects("超过 " + str(MAX_REDIRECTS) + " 跳：" + url)


def _state_path() -> Path:
    raw = os.environ.get(STATE_ENV)
    if raw:
        return Path(raw)
    return Path.home() / ".whale-ying-retrieval" / "robots.json"


def _load_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 状态文件坏了就当没有，不 crash
        return {}
    return data if isinstance(data, dict) else {}


def _save_state(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)  # 原子替换，别留半个文件


def _merge_state(path: Path, origin: str, entry: dict) -> None:
    """按 fetched_at 合并：**更旧的那次写入不许覆盖更新的**（防旧 allow 盖掉新 deny）。

    平局（时间戳相同）时**deny 优先** —— 失败要朝安全那侧倒。
    """
    state = _load_state(path)
    current = state.get(origin)
    if isinstance(current, dict):
        current_at = float(current.get("fetched_at") or 0)
        entry_at = float(entry.get("fetched_at") or 0)
        if current_at > entry_at:
            return  # 别人写得更新，放弃这次
        if current_at == entry_at and not current.get("allow") and entry.get("allow"):
            return  # 平局：不许拿 allow 覆盖 deny
        if not current.get("allow") and not entry.get("allow"):
            previous = current.get("first_denied")
            if previous:
                entry["first_denied"] = min(
                    float(entry.get("first_denied") or previous), float(previous)
                )
    state[origin] = entry
    _save_state(path, state)


def _fetch_robots(url: str, origin: str, transport, timeout: float) -> tuple[bool, object]:
    try:
        _, status, _, body = open_url(origin + "/robots.txt", timeout=timeout, transport=transport)
    except (SSRFBlocked, TooManyRedirects):
        return False, "blocked"
    except Exception:  # noqa: BLE001 - 超时 / DNS / 连接失败都算不可达
        return False, "unreachable"
    if 200 <= status < 300:
        parser = urllib.robotparser.RobotFileParser()
        parser.parse(body[:ROBOTS_MAX_BYTES].decode("utf-8", "replace").splitlines())
        return parser.can_fetch(UA, url), status
    if 400 <= status < 500:
        return True, status
    return False, status


def robots_allowed(
    url: str,
    *,
    timeout: float = 6.0,
    transport=None,
    state_path: Path | str | None = None,
    now: float | None = None,
) -> bool:
    """RFC 9309 三态，判定落盘：200 解析 / 4xx 放行 / 5xx 或不可达 = 完全禁止。"""
    now = time.time() if now is None else now
    path = Path(state_path) if state_path else _state_path()
    parts = urllib.parse.urlsplit(url)
    origin = parts.scheme + "://" + parts.netloc

    state = _load_state(path)
    entry = state.get(origin)
    if isinstance(entry, dict):
        first_denied = float(entry.get("first_denied") or now)
        if not entry.get("allow") and now - first_denied >= ROBOTS_MAX_DENY:
            return True  # 不可达持续约 30 天 ⇒ MAY 当成 unavailable（放行）
        if now < float(entry.get("next_retry") or 0):
            return bool(entry.get("allow"))

    allow, status = _fetch_robots(url, origin, transport or _default_transport, timeout)

    previous_first_denied = None
    if isinstance(entry, dict):
        previous_first_denied = entry.get("first_denied")
    _merge_state(
        path,
        origin,
        {
            "allow": allow,
            "next_retry": now + ROBOTS_TTL,
            "first_denied": None if allow else (previous_first_denied or now),
            "fetched_at": now,
            "status": status,
        },
    )
    return allow


def fetch_text(
    url: str,
    *,
    timeout: float = 10.0,
    fail_open: bool = False,
    reason: str = "",
    transport=None,
    state_path: Path | str | None = None,
) -> str:
    """取已知 URL 的正文（HTML/纯文本）。fail_open 默认关；打开必须写 reason。"""
    if fail_open and not reason.strip():
        raise ValueError("fail_open=True 必须写 reason（默认安全，开要留痕）")
    assert_safe_url(url)
    if not fail_open and not robots_allowed(url, timeout=timeout, transport=transport, state_path=state_path):
        raise RobotsDisallowed("robots 三态判为禁止（规则禁止 / 5xx / 超时 / DNS 失败）：" + url)
    final, _, headers, body = open_url(url, timeout=timeout, transport=transport)
    content_type = (headers.get("content-type") or "").lower()
    if "application/pdf" in content_type or final.lower().endswith(".pdf"):
        raise UnsupportedContent("PDF 解析还没做（v0.1 再接），不假装能抓：" + final)
    if "text/html" not in content_type and "text/plain" not in content_type:
        raise UnsupportedContent("不支持的 Content-Type：" + content_type)
    text = body.decode("utf-8", "replace")
    text = _SCRIPT.sub(" ", text)
    text = _TAG.sub(" ", text)
    return " ".join(text.split())
