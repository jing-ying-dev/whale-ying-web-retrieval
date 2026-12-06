"""HTTP 小工具：certifi CA、UA、超时、429 显式上报。

为什么不用默认 ssl context：这台机默认 CA 路径坏（openssl_cafile 指向不存在的
cert.pem），Python 直连 https 默认验证失败；certifi 自带的那份不受影响
（2026-11-30 实测，流水 1130-1~4）。
"""

from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.request

UA = "whale-ying-web-retrieval/0.1 (+https://github.com/jing-ying-dev/whale-ying-benchmark-lab)"
DEFAULT_TIMEOUT = 15.0


class HttpError(RuntimeError):
    """普通请求失败。"""


class RateLimited(HttpError):
    """429：调用方该退避，不该当成「没结果」。"""

    def __init__(self, url: str, retry_after: str | None = None) -> None:
        super().__init__("429 rate limited: " + url)
        self.url = url
        self.retry_after = retry_after


_CTX: ssl.SSLContext | None = None


def ssl_context() -> ssl.SSLContext:
    try:
        import certifi  # 可选依赖：有就用它的 CA
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001 - 没有 certifi 就退回系统 CA，别把插件卡死
        return ssl.create_default_context()


def _context() -> ssl.SSLContext:
    global _CTX
    if _CTX is None:
        _CTX = ssl_context()
    return _CTX


def get_bytes(
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    headers: dict[str, str] | None = None,
    retries: int = 1,
) -> tuple[bytes, dict[str, str]]:
    """取字节。429 立即抛 RateLimited（重试由调用方决定）；其他错误重试 retries 次。"""
    last: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_context()) as resp:
                return resp.read(), dict(resp.headers.items())
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                raise RateLimited(url, retry_after) from exc
            last = exc
        except Exception as exc:  # noqa: BLE001 - 网络类失败统一收口
            last = exc
        if attempt < retries:
            time.sleep(0.8 * (attempt + 1))
    raise HttpError("请求失败：" + url + "（" + type(last).__name__ + "：" + str(last)[:160] + "）")


def get_json(url: str, **kwargs) -> object:
    body, _ = get_bytes(url, **kwargs)
    return json.loads(body.decode("utf-8"))
