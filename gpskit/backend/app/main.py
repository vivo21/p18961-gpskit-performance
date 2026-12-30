"""FastAPI 应用入口。"""
from __future__ import annotations

import json
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import routes_export, routes_summary, routes_trajectory, routes_vehicles
from .db import get_engine_v2, get_session
from .errors import AppError

logger = logging.getLogger("gpskit")

app = FastAPI(title="gpskit", version="1.0.0")
app.include_router(routes_vehicles.router)
app.include_router(routes_trajectory.router)
app.include_router(routes_summary.router)
app.include_router(routes_export.router)


def _error(code: str, message: str, details=None) -> dict:
    return {"error": {"code": code, "message": message, "details": details}}


@app.exception_handler(AppError)
async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=_error(exc.code, exc.message, exc.details),
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    details = json.loads(json.dumps(exc.errors(), default=str))
    return JSONResponse(
        status_code=422,
        content=_error("VALIDATION_ERROR", "请求参数不合法", details),
    )


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
    message = exc.detail if isinstance(exc.detail, str) else "请求失败"
    return JSONResponse(status_code=exc.status_code, content=_error(code, message, None))


@app.exception_handler(Exception)
async def unexpected_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error: %s", exc)
    return JSONResponse(status_code=500, content=_error("INTERNAL_ERROR", "服务内部错误", None))


@app.get("/api/health")
def health():
    session = None
    try:
        session = next(get_session())
        session.execute(text("SELECT 1"))
        return {"status": "ok", "database": "ok"}
    except Exception:  # noqa: BLE001
        return JSONResponse(status_code=503, content=_error("DATABASE_UNAVAILABLE", "数据库不可用", None))
    finally:
        if session is not None:
            session.close()
