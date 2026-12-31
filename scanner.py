"""单任务调度器：限制在途连接与启动速率，只保留本次结果。"""

import asyncio
import logging
from collections import Counter
from dataclasses import asdict, dataclass
from ipaddress import ip_address
from time import monotonic
from uuid import uuid4

from prober import HTTPS_HOSTS, Method, Prober, Sample

MAX_CONCURRENCY = 200
MAX_ATTEMPTS = 10
STARTS_PER_SECOND = 40


@dataclass(frozen=True, slots=True)
class Options:
    method: Method = "tcp"
    concurrency: int = MAX_CONCURRENCY
    attempts: int = 3
    domain: str = HTTPS_HOSTS[0]


@dataclass(frozen=True, slots=True)
class Result:
    ip: str
    avg_ms: float | None
    min_ms: float | None
    max_ms: float | None
    loss_pct: float
    available: bool
    error: str | None


def summarize(ip: str, samples: list[Sample]) -> Result:
    latencies = [s.ms for s in samples if s.ms is not None]
    failures = Counter(s.error for s in samples if s.error)
    return Result(
        ip=ip,
        avg_ms=round(sum(latencies) / len(latencies), 2) if latencies else None,
        min_ms=round(min(latencies), 2) if latencies else None,
        max_ms=round(max(latencies), 2) if latencies else None,
        loss_pct=round(100 * (len(samples) - len(latencies)) / len(samples), 1),
        available=bool(latencies),
        error="、".join(f"{reason} ×{count}" for reason, count in failures.items()) or None,
    )


def sort_key(row: Result):
    address = ip_address(row.ip)
    return (not row.available, row.avg_ms, row.loss_pct, address.version, int(address))


class Scanner:
    def __init__(self):
        self.task: asyncio.Task | None = None
        self.scan_id: str | None = None
        self.state = "idle"
        self.options = Options()
        self.rows: list[Result] = []
        self.total = self.attempts_done = 0
        self.started = self.ended = 0.0
        self.error: str | None = None
        self._next_start = 0.0

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    def start(self, ips: list[str], options: Options):
        if self.busy:
            raise RuntimeError("已有测量任务运行中")
        self.scan_id = uuid4().hex
        self.state = "running"
        self.options = options
        self.rows = []
        self.total = len(ips)
        self.attempts_done = 0
        self.started, self.ended = monotonic(), 0.0
        self.error = None
        self.task = asyncio.create_task(self._run(ips), name="edge-latency")

    async def _run(self, ips: list[str]):
        opts = self.options
        pending = iter(ips)
        gate = asyncio.Lock()
        workers = min(opts.concurrency, len(ips))

        async def worker(prober: Prober):
            # 在同一事件循环中取下一个 IP，不需要为每个 IP 创建任务。
            for ip in pending:
                samples = []
                for _ in range(opts.attempts):
                    # 只给发起动作限速，不在锁内等网络；等待不计入延迟。
                    async with gate:
                        delay = self._next_start - monotonic()
                        if delay > 0:
                            await asyncio.sleep(delay)
                        self._next_start = monotonic() + 1 / STARTS_PER_SECOND
                    samples.append(await prober.measure(ip))
                    self.attempts_done += 1
                self.rows.append(summarize(ip, samples))

        try:
            async with Prober(opts.method, opts.domain, workers) as prober:
                async with asyncio.TaskGroup() as group:
                    for _ in range(workers):
                        group.create_task(worker(prober))
            self.state = "completed"
        except asyncio.CancelledError:
            self.state = "cancelled"
            raise
        except Exception:
            logging.exception("测量任务异常退出")
            self.error = "测量异常终止，请检查终端日志"
            self.state = "failed"
        finally:
            self.ended = monotonic()

    async def cancel(self):
        task = self.task
        if task is not None and not task.done():
            if not task.cancelling():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            # 如果任务在协程第一次运行前就被取消，_run 的 finally 不会执行。
            if self.task is task and self.state == "running":
                self.state, self.ended = "cancelled", monotonic()

    def progress(self) -> dict:
        elapsed = (self.ended or monotonic()) - self.started if self.started else 0
        return {
            "scan_id": self.scan_id, "status": self.state, "error": self.error,
            "total": self.total, "completed": len(self.rows),
            "attempts_done": self.attempts_done, "attempts_total": self.total * self.options.attempts,
            "elapsed_ms": round(1000 * elapsed), "options": asdict(self.options),
        }

    def result(self) -> dict:
        return {
            **self.progress(),
            "results": [asdict(r) for r in sorted(self.rows, key=sort_key)],
        }
