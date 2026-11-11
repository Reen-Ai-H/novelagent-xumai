"""应用装配：存储、模型、后台 worker、接口与前端静态资源。

启动：python -m uvicorn server.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import router
from .auth import RateLimiter, protect_request, router as auth_router
from .config import PROJECT_ROOT, Settings, settings as default_settings
from .demo import seed_demo
from .llm import LLM, build_llm
from .pipeline import run_job
from .store import Store

logger = logging.getLogger("xumai")
WEB_DIST = PROJECT_ROOT / "web" / "dist"


async def _worker(app: FastAPI) -> None:
    """单 worker 串行处理拆解任务；章节级并发在管线内部。进程重启后自动续跑。"""

    store: Store = app.state.store
    while True:
        try:
            claimed = await asyncio.to_thread(store.claim_job)
            if claimed is None:
                await asyncio.sleep(1.0)
                continue
            await run_job(store, app.state.llm, app.state.settings, *claimed)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("worker loop error")
            await asyncio.sleep(2.0)


def create_app(settings: Settings | None = None, llm: LLM | None = None, *, worker: bool = True) -> FastAPI:
    """测试可注入临时 data_dir 与 fake LLM；worker=False 时由测试手动驱动 run_job。"""

    cfg = settings or default_settings

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(_worker(app), name="xumai-worker") if worker else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            close = getattr(app.state.llm, "aclose", None)
            if close is not None:
                await close()

    app = FastAPI(title="叙脉 · 拆书", version="2.0.0", lifespan=lifespan)
    app.state.settings = cfg
    app.state.store = Store(cfg.db_path)
    app.state.llm = llm if llm is not None else build_llm(cfg)
    app.state.auth_limiter = RateLimiter()
    app.middleware("http")(protect_request)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        # FastAPI's default includes rejected input (passwords or novel text).
        return JSONResponse(status_code=422, content={"detail": "请求内容不符合格式要求。"})

    if cfg.seed_demo and cfg.auth_mode == "local":
        seed_demo(app.state.store)
    app.include_router(router)
    app.include_router(auth_router)

    if (WEB_DIST / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str) -> FileResponse:
            if path.startswith("api/"):
                raise HTTPException(404)
            file = (WEB_DIST / path).resolve()
            if path and file.is_file() and WEB_DIST.resolve() in file.parents:
                return FileResponse(file)
            return FileResponse(WEB_DIST / "index.html")

    return app


app = create_app()
