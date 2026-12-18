"""FastAPI dependencies: settings, database, authenticated user."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db.session import Database
from studio_core.errors import Unauthorized
from studio_core.settings import Settings

_bearer = HTTPBearer(auto_error=False)


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_database(request: Request) -> Database:
    db: Database = request.app.state.db
    return db


async def get_session(
    db: Annotated[Database, Depends(get_database)],
) -> AsyncIterator[AsyncSession]:
    """One unit of work per request: commit on success, roll back on error."""
    async with db.session() as session:
        yield session


def require_user(
    settings: Annotated[Settings, Depends(get_settings)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    """E-mail of the caller, from a short-lived HS256 JWT minted by the web console."""
    if settings.auth_disabled:
        return "dev@localhost"
    if settings.api_jwt_secret is None:
        raise Unauthorized("API authentication is not configured (API_JWT_SECRET)")
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise Unauthorized("missing bearer token")
    try:
        claims = jwt.decode(
            credentials.credentials,
            settings.api_jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            audience=settings.api_jwt_audience,
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise Unauthorized(f"invalid token: {exc}") from None
    email = str(claims.get("email") or claims["sub"]).lower()
    if email not in settings.allowed_emails:
        raise Unauthorized("user is not on the allowlist")
    return email


SettingsDep = Annotated[Settings, Depends(get_settings)]
DatabaseDep = Annotated[Database, Depends(get_database)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
UserDep = Annotated[str, Depends(require_user)]
