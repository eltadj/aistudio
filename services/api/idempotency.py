"""`Idempotency-Key` on every mutation (docs/plan.md, section 16; ADR 0001).

    @router.post(...)
    async def create(..., idem: IdempotencyDep, session: SessionDep):
        if (replay := await idem.replay(session)) is not None:
            return replay
        ...
        return await idem.respond(session, 201, dto)

The stored response is written in the request's transaction, so it exists exactly when the
mutation was committed. A key reused with another request, or by a concurrent request, is a
409 `idempotency_conflict`.
"""

from __future__ import annotations

import hashlib
from typing import Annotated, Any

from fastapi import Depends, Header, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.deps import UserDep
from studio_core.db import models
from studio_core.errors import IdempotencyConflict

REPLAYED_HEADER = "Idempotency-Replayed"


class Idempotency:
    def __init__(self, *, principal: str, key: str | None, method: str, path: str, digest: str):
        self.principal = principal
        self.key = key
        self.method = method
        self.path = path
        self.digest = digest

    async def replay(self, session: AsyncSession) -> JSONResponse | None:
        if self.key is None:
            return None
        row = await session.get(models.IdempotencyKey, (self.principal, self.key))
        if row is None:
            return None
        if (row.method, row.path, row.request_sha256) != (self.method, self.path, self.digest):
            raise IdempotencyConflict("Idempotency-Key was already used for another request")
        return JSONResponse(
            row.response, status_code=row.status_code, headers={REPLAYED_HEADER: "true"}
        )

    async def respond(self, session: AsyncSession, status_code: int, payload: Any) -> JSONResponse:
        content = (
            payload.model_dump(mode="json")
            if isinstance(payload, BaseModel)
            else jsonable_encoder(payload)
        )
        if self.key is not None:
            session.add(
                models.IdempotencyKey(
                    principal=self.principal,
                    key=self.key,
                    method=self.method,
                    path=self.path,
                    request_sha256=self.digest,
                    status_code=status_code,
                    response=content,
                )
            )
            try:
                await session.flush()
            except IntegrityError as exc:
                raise IdempotencyConflict(
                    "a request with this Idempotency-Key is being processed"
                ) from exc
        return JSONResponse(content, status_code=status_code)


async def get_idempotency(
    request: Request,
    user: UserDep,
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            min_length=1,
            max_length=255,
            description="Replays the stored response when the same request is sent again",
        ),
    ] = None,
) -> Idempotency:
    body = await request.body()
    path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    digest = hashlib.sha256(request.method.encode() + b"\n" + path.encode() + b"\n" + body)
    return Idempotency(
        principal=user,
        key=idempotency_key,
        method=request.method,
        path=path,
        digest=digest.hexdigest(),
    )


IdempotencyDep = Annotated[Idempotency, Depends(get_idempotency)]
