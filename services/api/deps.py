"""FastAPI dependencies: settings, database, authenticated user."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated, Any

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import Actor, AssetService, ObjectStore
from studio_core.config import AssetsConfig, LintConfig, UiConfig
from studio_core.db.session import Database
from studio_core.errors import Forbidden, Unauthorized
from studio_core.lab.backends import BackendPool
from studio_core.lab.generations import GenerationService
from studio_core.lab.launcher import GenerationLauncher
from studio_core.lab.runner import GenerationRunner, LabDeps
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


def _claims(
    settings: Annotated[Settings, Depends(get_settings)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> dict[str, Any]:
    """Claims of the caller's token: a short-lived HS256 JWT minted by the web console."""
    if settings.auth_disabled:
        return {"sub": "dev@localhost", "email": "dev@localhost"}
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
    return {**claims, "email": email}


def require_user(claims: Annotated[dict[str, Any], Depends(_claims)]) -> str:
    """E-mail of the person behind the call (an agent acts on someone's behalf)."""
    return str(claims["email"])


def require_actor(claims: Annotated[dict[str, Any], Depends(_claims)]) -> Actor:
    """Who acts: the person, or an agent acting for them when the token carries an RFC 8693
    `act` claim (`{"act": {"sub": "agent:<role>"}}`). Human-only decisions (anchors) check it."""
    act = claims.get("act")
    if isinstance(act, dict) and isinstance(act.get("sub"), str):
        kind, _, name = act["sub"].partition(":")
        if kind in ("agent", "system") and name:
            return Actor(kind, name)
        raise Unauthorized(f"unknown actor {act['sub']!r} in the token")
    return Actor("human", str(claims["email"]))


def require_human(actor: Annotated[Actor, Depends(require_actor)]) -> str:
    """The person's e-mail: a decision an agent may never take, even acting for them
    (approving a proposal, changing the rules, signing a gate)."""
    if not actor.is_human:
        raise Forbidden("only a person takes this decision", actor=actor.reviewer)
    return actor.name


SettingsDep = Annotated[Settings, Depends(get_settings)]
DatabaseDep = Annotated[Database, Depends(get_database)]
# scope="function": the unit of work commits before the response is sent, so a failed
# commit becomes an error response instead of a 2xx for a rolled-back write.
SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]
UserDep = Annotated[str, Depends(require_user)]
ActorDep = Annotated[Actor, Depends(require_actor)]
HumanDep = Annotated[str, Depends(require_human)]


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


# ------------------------------------------------------------------ Creative Lab
def get_backends(request: Request) -> BackendPool:
    """Back ends built once for the process: the API only calls `build` (pure) on them."""
    backends: BackendPool = request.app.state.backends
    return backends


def get_launcher(request: Request) -> GenerationLauncher:
    launcher: GenerationLauncher = request.app.state.launcher
    return launcher


BackendsDep = Annotated[BackendPool, Depends(get_backends)]
LauncherDep = Annotated[GenerationLauncher, Depends(get_launcher)]


def get_generation_service(
    session: SessionDep,
    settings: SettingsDep,
    store: Annotated[ObjectStore, Depends(get_object_store)],
    backends: BackendsDep,
) -> GenerationService:
    return GenerationService(session, store, backends, presign_ttl_s=settings.s3_presign_ttl_s)


def get_generation_runner(
    request: Request,
    db: DatabaseDep,
    settings: SettingsDep,
    store: Annotated[ObjectStore, Depends(get_object_store)],
    backends: BackendsDep,
    guard: BudgetGuardDep,
) -> GenerationRunner:
    """To end a generation whose workflow never started (or is gone), as the worker would."""
    config: AssetsConfig = request.app.state.assets_config
    return GenerationRunner(
        LabDeps(
            db=db,
            store=store,
            assets_config=config,
            guard=guard,
            backends=backends,
            presign_ttl_s=settings.s3_presign_ttl_s,
        )
    )


GenerationServiceDep = Annotated[GenerationService, Depends(get_generation_service)]
GenerationRunnerDep = Annotated[GenerationRunner, Depends(get_generation_runner)]
