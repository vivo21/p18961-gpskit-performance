"""API 密钥鉴权与车队数据隔离。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Depends, Header

from .config import get_settings
from .errors import AppError


@dataclass(frozen=True)
class AuthContext:
    role: str
    fleet: str


def require_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> AuthContext:
    settings = get_settings()
    info = settings.api_keys.get(x_api_key or "")
    if not info:
        raise AppError("UNAUTHORIZED", "缺少或无效的 API 密钥", 401)
    return AuthContext(role=str(info.get("role", "viewer")), fleet=str(info.get("fleet", "*")))


def require_write(ctx: AuthContext = Depends(require_key)) -> AuthContext:
    if ctx.role not in {"admin", "operator"}:
        raise AppError("FORBIDDEN", "当前密钥没有写入权限", 403)
    return ctx


def can_access_fleet(ctx: AuthContext, fleet: str) -> bool:
    return ctx.fleet == "*" or ctx.fleet == fleet


def ensure_fleet_access(ctx: AuthContext, vehicle: Any) -> None:
    """初始实现只校验密钥角色，尚未按车队隔离（第三轮需求才补上）。"""
    return None
