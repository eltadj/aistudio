"""FastAPI dependencies: settings, database, authenticated user."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService, ObjectStore
from studio_core.config import AssetsConfig, LintConfig, UiConfig
from studio_core.db.session import Database
from studio_core.errors import Unauthorized
from studio_core.ledger.lint import CanonLinter
from studio_core.ledger.lint.linter import UniverseLinter
from studio_core.media import MediaTools
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.llm import LLMClient
from studio_core.realtime import RealtimeHub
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
# scope="function": the unit of work commits before the response is sent, so a failed
# commit becomes an error response instead of a 2xx for a rolled-back write.
SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]
UserDep = Annotated[str, Depends(require_user)]


def get_linter(request: Request, session: SessionDep, settings: SettingsDep) -> CanonLinter:
    """Canon linter for change set validation. Without an LLM client (until BudgetGuard is
    wired, M3) only the structured executor runs."""
    llm: LLMClient | None = getattr(request.app.state, "llm", None)
    config: LintConfig = request.app.state.lint_config
    return UniverseLinter(session, llm, model=settings.agent_models.lint, config=config)


LinterDep = Annotated[CanonLinter, Depends(get_linter)]


def get_object_store(request: Request) -> ObjectStore:
    store: ObjectStore = request.app.state.store
    return store


def get_asset_service(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    store: Annotated[ObjectStore, Depends(get_object_store)],
) -> AssetService:
    config: AssetsConfig = request.app.state.assets_config
    return AssetService(
        session,
        store,
        config,
        presign_ttl_s=settings.s3_presign_ttl_s,
        media=MediaTools(config.media),
    )


AssetServiceDep = Annotated[AssetService, Depends(get_asset_service)]


def get_budget_guard(request: Request, db: DatabaseDep) -> BudgetGuard:
    return BudgetGuard(db, request.app.state.budget_config)


def get_ui_config(request: Request) -> UiConfig:
    config: UiConfig = request.app.state.ui_config
    return config


BudgetGuardDep = Annotated[BudgetGuard, Depends(get_budget_guard)]
UiConfigDep = Annotated[UiConfig, Depends(get_ui_config)]


def get_realtime(request: Request, db: Annotated[Database, Depends(get_database)]) -> RealtimeHub:
    """The process's LISTEN hub, created with the first stream."""
    hub: RealtimeHub | None = getattr(request.app.state, "realtime", None)
    if hub is None:
        hub = RealtimeHub(db.engine.url.render_as_string(hide_password=False))
        request.app.state.realtime = hub
    return hub


RealtimeDep = Annotated[RealtimeHub, Depends(get_realtime)]
