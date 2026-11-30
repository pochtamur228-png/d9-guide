"""Сборка FastAPI-приложения FINTRACK."""
import logging

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import analytics, banking, categories, imports, planning, settings, telegram, transactions, wallets
from app.config import get_settings
from app.security.deps import require_owner
from app.security.ratelimit import RateLimitMiddleware
from app.services.ledger import LedgerError
import integrations.banking  # noqa: F401  (регистрирует провайдеров)

log = logging.getLogger("fintrack")


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title="FINTRACK",
        version="0.2.0",
        docs_url=None if s.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if s.is_production else "/openapi.json",
    )
    app.add_middleware(RateLimitMiddleware, per_minute=s.rate_limit_per_minute)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.exception_handler(LedgerError)
    async def ledger_error(_: Request, e: LedgerError):
        return JSONResponse({"error": e.code, "detail": e.detail}, status_code=e.status)

    @app.exception_handler(IntegrityError)
    async def integrity_error(_: Request, e: IntegrityError):
        # нарушение ограничений БД, не пойманное раньше: не 500, а понятный конфликт без подробностей
        log.warning("integrity error: %s", type(e.orig).__name__ if e.orig else "?")
        return JSONResponse({"error": "integrity_error", "detail": "Операция нарушает правила учёта и не сохранена"},
                            status_code=409)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, e: StarletteHTTPException):
        code = e.detail if isinstance(e.detail, str) else "error"
        return JSONResponse({"error": code, "detail": code}, status_code=e.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, e: RequestValidationError):
        # без поля input — чтобы суммы и тексты не возвращались в ответе и не попадали в логи
        errs = [{"field": ".".join(str(x) for x in err.get("loc", [])[1:]), "message": err.get("msg", "")}
                for err in e.errors()]
        return JSONResponse({"error": "validation", "detail": errs}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, e: Exception):
        log.error("unhandled error: %s", type(e).__name__)
        return JSONResponse({"error": "internal", "detail": "Внутренняя ошибка"}, status_code=500)

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"ok": True}

    api = APIRouter(prefix="/api/v1", dependencies=[Depends(require_owner)])
    for r in (settings.router, wallets.router, categories.router, transactions.router, analytics.router,
              imports.router, planning.router, banking.router):
        api.include_router(r)
    app.include_router(api)
    app.include_router(telegram.router)
    return app


def __getattr__(name):  # ленивое создание: uvicorn app.main:app
    if name == "app":
        return create_app()
    raise AttributeError(name)
