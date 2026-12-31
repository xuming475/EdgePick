"""单次测量。TCP 和 HTTPS 都只连接已校验的数字地址，固定使用 443。"""

import asyncio
import socket
import ssl
from contextlib import suppress
from dataclasses import dataclass
from time import perf_counter
from typing import Literal

import aiohttp

Method = Literal["tcp", "https"]
HTTPS_HOSTS = ("www.cloudflare.com", "speed.cloudflare.com")
TIMEOUT_SECONDS = 4.0


@dataclass(frozen=True, slots=True)
class Sample:
    ms: float | None = None
    error: str | None = None


class Prober:
    def __init__(self, method: Method, domain: str, concurrency: int):
        self.method = method
        self.domain = domain
        self.concurrency = concurrency
        self.session: aiohttp.ClientSession | None = None

    async def __aenter__(self):
        if self.method == "https":
            # 共享 TLS 配置但不复用连接；每次都要重新测量握手时间。
            connector = aiohttp.TCPConnector(limit=self.concurrency, force_close=True)
            self.session = aiohttp.ClientSession(
                connector=connector, timeout=aiohttp.ClientTimeout(total=TIMEOUT_SECONDS),
                trust_env=False, cookie_jar=aiohttp.DummyCookieJar(), auto_decompress=False,
            )
        return self

    async def __aexit__(self, *_):
        if self.session is not None:
            await self.session.close()

    async def _tcp(self, ip: str) -> Sample:
        start = perf_counter()
        _, writer = await asyncio.open_connection(ip, 443)
        ms = (perf_counter() - start) * 1000
        writer.close()
        with suppress(OSError):
            await writer.wait_closed()
        return Sample(ms)

    async def _https(self, ip: str) -> Sample:
        assert self.session is not None
        address = f"[{ip}]" if ":" in ip else ip
        start = perf_counter()
        # URL 指向指定 IP，Host 和 TLS SNI 均用真实域名。保留系统证书校验，
        # 不跟随重定向，避免第二次请求改走 DNS 解析到的其他节点。
        async with self.session.get(
            f"https://{address}/", server_hostname=self.domain,
            headers={"Host": self.domain, "Connection": "close"},
            allow_redirects=False,
        ) as response:
            ms = (perf_counter() - start) * 1000
            if 200 <= response.status < 400:
                return Sample(ms)
            return Sample(error=f"HTTP {response.status}")

    async def measure(self, ip: str) -> Sample:
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                return await (self._tcp(ip) if self.method == "tcp" else self._https(ip))
        except TimeoutError:
            return Sample(error="超时")
        except (socket.gaierror, aiohttp.ClientConnectorDNSError):
            return Sample(error="DNS 解析失败")
        except (ssl.SSLError, aiohttp.ClientSSLError):
            return Sample(error="TLS 验证或握手失败")
        except ConnectionRefusedError:
            return Sample(error="连接被拒绝")
        except (OSError, aiohttp.ClientError):
            return Sample(error="网络或响应异常")
