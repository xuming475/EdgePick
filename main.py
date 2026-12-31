"""启动方式：python main.py。只在本机回环接口上提供网页和 API。"""

import argparse
import asyncio
import socket
import threading
import webbrowser
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ip_utils import DEFAULT_CIDRS, MAX_ADDRESSES, MAX_INPUT, AddressInput, expand_ips, source_text
from prober import HTTPS_HOSTS, TIMEOUT_SECONDS, Method
from scanner import MAX_ATTEMPTS, MAX_CONCURRENCY, STARTS_PER_SECOND, Options, Scanner

STATIC = Path(__file__).resolve().parent / "static"
HOST = "127.0.0.1"
DEFAULT = Options()


class Sources(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ips: AddressInput = None
    cidrs: AddressInput = None

    def addresses(self) -> list[str]:
        try:
            return expand_ips(self.ips, self.cidrs)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc


class ScanRequest(Sources):
    method: Method = DEFAULT.method
    concurrency: int = Field(default=DEFAULT.concurrency, ge=1, le=MAX_CONCURRENCY)
    attempts: int = Field(default=DEFAULT.attempts, ge=1, le=MAX_ATTEMPTS)
    domain: str = DEFAULT.domain


def create_app() -> FastAPI:
    scanner = Scanner()
    last_input = ""

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            await scanner.cancel()

    app = FastAPI(title="EdgePick", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # 只接受同源页面或本地无 Origin 的 API 客户端，不开放跨域调用。
        origin = request.headers.get("origin")
        if (origin and origin != f"http://{request.headers.get('host')}") or (
            request.headers.get("sec-fetch-site") == "cross-site"
        ):
            return JSONResponse({"detail": "仅允许本机同源请求"}, status_code=403)
        if request.method == "POST":
            mime = request.headers.get("content-type", "").split(";")[0].strip().lower()
            if mime != "application/json":
                return JSONResponse({"detail": "请使用 JSON 请求体"}, status_code=415)
            if int(request.headers.get("content-length", 0)) > 256 * 1024:
                return JSONResponse({"detail": "请求内容过长"}, status_code=413)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, exc: RequestValidationError):
        field = exc.errors()[0]["loc"][-1]
        messages = {
            "concurrency": f"并发数必须是 1–{MAX_CONCURRENCY} 的整数",
            "attempts": f"探测次数必须是 1–{MAX_ATTEMPTS} 的整数",
            "method": "探测方式必须是 tcp 或 https",
            "ips": "ips 必须是字符串或字符串数组",
            "cidrs": "cidrs 必须是字符串或字符串数组",
        }
        return JSONResponse({"detail": messages.get(field, "请求参数或 JSON 格式不正确")}, status_code=422)

    @app.get("/")
    async def home():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/config")
    async def config():
        return {
            "cidrs": DEFAULT_CIDRS, "defaults": asdict(DEFAULT), "domains": HTTPS_HOSTS,
            "max_addresses": MAX_ADDRESSES, "max_input": MAX_INPUT,
            "max_concurrency": MAX_CONCURRENCY, "max_attempts": MAX_ATTEMPTS,
            "timeout": TIMEOUT_SECONDS, "starts_per_second": STARTS_PER_SECOND,
        }

    @app.post("/api/preview")
    async def preview(data: Sources):
        return {"total": len(data.addresses())}

    @app.post("/api/scan", status_code=202)
    async def scan(data: ScanRequest):
        nonlocal last_input
        if scanner.busy:
            raise HTTPException(409, "已有任务运行中，请等待完成或停止当前任务")
        if data.domain not in HTTPS_HOSTS:
            raise HTTPException(422, "请选择内置的 Cloudflare HTTPS 域名")
        ips = data.addresses()
        options = Options(data.method, data.concurrency, data.attempts, data.domain)
        scanner.start(ips, options)
        last_input = source_text(data.ips, data.cidrs)
        return scanner.progress()

    def check_id(scan_id: str | None):
        if scan_id is not None and scan_id != scanner.scan_id:
            raise HTTPException(409, "当前任务已更换，请刷新查看最新结果")

    @app.get("/api/progress")
    async def progress(scan_id: str | None = None):
        check_id(scan_id)
        return scanner.progress()

    @app.get("/api/result")
    async def result(scan_id: str | None = None, include_input: bool = False):
        check_id(scan_id)
        data = scanner.result()
        # 刷新页面或从另一个标签打开时再回填，轮询不必反复传送原始输入。
        if include_input:
            data["input"] = last_input
        return data

    @app.post("/api/cancel")
    async def cancel(scan_id: str):
        check_id(scan_id)
        await scanner.cancel()
        check_id(scan_id)
        return scanner.progress()

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()


def open_browser(url: str):
    try:
        if webbrowser.open(url, new=2):
            return
    except Exception as exc:
        print(f"打开浏览器失败：{exc}")
    print(f"请手动访问 {url}", flush=True)


async def serve(auto_open: bool):
    # 端口 0 让操作系统选择空闲端口；同一个 socket 直接交给 Uvicorn，避免抢占。
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((HOST, 0))
        sock.listen(128)
        sock.setblocking(False)
        port = sock.getsockname()[1]
        config = uvicorn.Config(app, host=HOST, port=port, log_level="warning", access_log=False,
                                proxy_headers=False, ws="none")
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve(sockets=[sock]))
        while not server.started and not task.done():
            await asyncio.sleep(0.025)
        if server.started:
            url = f"http://{HOST}:{port}/"
            print(f"EdgePick  |  {url}  |  Ctrl+C 退出", flush=True)
            if auto_open:
                threading.Thread(target=open_browser, args=(url,), daemon=True).start()
        await task


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cloudflare IP 优选工具")
    parser.add_argument("--no-browser", action="store_true", help="仅打印地址，不打开浏览器")
    args = parser.parse_args()
    try:
        asyncio.run(serve(not args.no_browser))
    except KeyboardInterrupt:
        pass
