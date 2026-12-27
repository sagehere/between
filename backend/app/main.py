from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from . import channels, push_service, cleanup, vault
from .routes import privacy
from .config import Settings, load_settings
from .crypto import Cipher
from .db import connect, init_db
from .routes import admin, ai_routes, auth, content, guides, home, library, notes, plans, preferences, push, records, spaces
from .seed import seed_all

logger = logging.getLogger("between")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
    cipher = Cipher(settings.encryption_key)
    init_db(settings.db_path)
    conn = connect(settings.db_path)
    try:
        cleanup.replay(conn,cipher)
        vault.migrate_departures(conn,cipher)
        cleanup.run_due(conn,cipher)
        seed_all(conn)
    finally:
        conn.close()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async def maintenance():
            while True:
                try:
                    await asyncio.to_thread(cleanup.maintain,settings,cipher)
                except Exception:
                    logger.exception("数据维护失败")
                await asyncio.sleep(3600)

        async def worker():
            while True:
                try:
                    await asyncio.to_thread(push_service.notification_tick, settings)
                except Exception:
                    logger.exception("notification worker failed")
                await asyncio.sleep(max(10, settings.notification_poll_seconds))

        async def receive():
            sender, offset = None, 0
            failures = 0
            while True:
                try:
                    sender, offset = await asyncio.to_thread(channels.poll, settings, cipher, sender, offset)
                    if failures and sender:
                        logger.info("Telegram 轮询已恢复")
                    failures = 0
                    if not sender:
                        await asyncio.sleep(3)
                except Exception as exc:
                    failures += 1
                    delay = min(60, 5 * 2 ** min(failures - 1, 4))
                    reason = type(exc).__name__
                    if isinstance(exc, channels.PushError):
                        delay = max(delay, exc.retry_after)
                        reason = f"{exc.message}，状态码 {exc.code or '未知'}"
                        if exc.code == 409:
                            reason += "，检查 Webhook 或重复轮询实例"
                        elif exc.code in (401, 404):
                            reason += "，检查机器人凭据"
                    if failures == 1 or failures % 10 == 0:
                        logger.warning("Telegram 绑定轮询失败（%s），%s 秒后重试", reason, delay)
                    await asyncio.sleep(delay)

        task = asyncio.gather(worker(), maintenance(), *([receive()] if settings.notification_worker_enabled else []))
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    app = FastAPI(
        title="之间 · Between",
        version=__version__,
        description="供成年相伴者使用的私密探索伴侣 API",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.state.cipher = cipher

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: https://mp.weixin.qq.com blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; font-src 'self' data:; object-src 'none'; "
            "base-uri 'self'; frame-ancestors 'none'; form-action 'self'",
        )
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(channels.PushError)
    async def push_error(request: Request, exc: channels.PushError):
        return JSONResponse(status_code=503 if exc.transient else 422, content={"detail": exc.message})

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(part) for part in first.get("loc", [])[1:]) or "请求"
        return JSONResponse(status_code=422, content={"detail": f"输入格式不正确（{loc}）：{first.get('msg', '')}"})

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "app": "between", "version": __version__}

    for router in (privacy.router, auth.router, spaces.router, spaces.invitation_router, admin.router, push.account_router):
        app.include_router(router)
    for router in (
        content.router,
        notes.router,
        guides.router,
        library.router,
        push.space_router,
        preferences.router,
        plans.router,
        records.router,
        ai_routes.router,
        home.router,
    ):
        app.include_router(router, prefix="/api/spaces/{space_id}")
        # Deprecated unscoped aliases keep existing single-space installations
        # working during a rolling page refresh. Multi-space accounts must use
        # the explicit space path above.
        app.include_router(router, prefix="/api")

    static_dir: Path = settings.static_dir
    assets_dir = static_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def spa(full_path: str):
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="接口不存在")
        index = static_dir / "index.html"
        if full_path and index.exists():
            candidate = (static_dir / full_path).resolve()
            try:
                candidate.relative_to(static_dir.resolve())
            except ValueError:
                raise HTTPException(status_code=404, detail="页面不存在")
            if candidate.is_file():
                return FileResponse(str(candidate))
        if index.exists():
            return FileResponse(str(index), headers={"Cache-Control": "no-cache"})
        return JSONResponse(
            {"name": "之间 · Between", "message": "前端尚未构建。请在 frontend 目录运行 pnpm install && pnpm build。"}
        )

    return app


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run("app.main:create_app", factory=True, host="127.0.0.1", port=8000)
