"""Fake back ends for tests: no network, no cost, deterministic answers."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from pydantic import BaseModel

from studio_core.errors import ProviderError
from studio_core.providers.llm import LLMCall, LLMResult, LLMUsage

Answer = BaseModel | Mapping[str, Any]
Responder = Callable[[LLMCall], Answer | None]


class FakeLLM:
    """Scripted LLM. Responders are tried in order; the first non-None answer wins.

    llm = FakeLLM().on(purpose="lint.forbidden_action", contains=["Gus", "grimpe"],
                       respond={"violated": True, "evidence": "Gus grimpe", "confidence": 0.9})
    """

    def __init__(self, *responders: Responder, default: Answer | None = None) -> None:
        self.responders: list[Responder] = list(responders)
        self.default = default
        self.calls: list[LLMCall] = []

    def on(
        self,
        *,
        respond: Answer | Callable[[LLMCall], Answer],
        purpose: str | None = None,
        contains: str | Sequence[str] = (),
    ) -> FakeLLM:
        needles = [contains] if isinstance(contains, str) else list(contains)

        def responder(call: LLMCall) -> Answer | None:
            if purpose is not None and call.purpose != purpose:
                return None
            text = call.prompt.lower()
            if not all(n.lower() in text for n in needles):
                return None
            return respond(call) if callable(respond) else respond

        self.responders.append(responder)
        return self

    def calls_for(self, purpose: str) -> list[LLMCall]:
        return [c for c in self.calls if c.purpose == purpose]

    async def structured[T: BaseModel](self, call: LLMCall, schema: type[T]) -> LLMResult[T]:
        self.calls.append(call)
        answer = next((a for r in self.responders if (a := r(call)) is not None), self.default)
        if answer is None:
            raise ProviderError(
                f"FakeLLM has no scripted answer for purpose '{call.purpose}'", retryable=False
            )
        data = answer.model_dump() if isinstance(answer, BaseModel) else dict(answer)
        output = schema.model_validate(data)
        usage = LLMUsage(input_tokens=len(call.prompt) // 4, output_tokens=len(str(data)) // 4)
        return LLMResult(output=output, model=call.model, usage=usage, request_id="fake")
