"""Canon lint rules: data stored per universe in `universes.config["rules"]`.

rules:
  - id: gus-cannot-climb
    kind: forbidden_action        # llm executor, on the script
    subject: character:gus
    actions: [climb, jump onto shelf]
    severity: blocker
  - id: laundromat-six-dryers
    kind: stage_invariant         # structured when the statement is a count, else llm
    location: location:laundromat
    statement: "There are exactly six dryers."
    aliases: [sécheuse]           # other names of the counted thing (script language)
    severity: high
  - id: gus-height-ratio
    kind: proportion              # perception executor, on takes (section 15)
    a: character:gus
    b: character:mira
    ratio: 0.6
    tolerance: 0.08
    severity: medium
  - id: mira-left-hand-bandage
    kind: derived                 # statements generated from active conditions
    subject: character:mira       # optional filters
    condition: bandage
    severity: high
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from studio_core.errors import InvalidInput
from studio_core.ir.shot import Severity

RULE_REF = r"^(character|location|prop|outfit|voice|creature|faction):[a-z0-9][a-z0-9-]*$"
RuleRef = Annotated[str, Field(pattern=RULE_REF)]
RuleId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$")]


class _Rule(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: RuleId
    severity: Severity = "high"
    description: str = ""
    enabled: bool = True


class ForbiddenActionRule(_Rule):
    kind: Literal["forbidden_action"] = "forbidden_action"
    subject: RuleRef
    actions: list[str] = Field(min_length=1)


class StageInvariantRule(_Rule):
    kind: Literal["stage_invariant"] = "stage_invariant"
    location: RuleRef
    statement: str = Field(min_length=1)
    aliases: list[str] = []


class ProportionRule(_Rule):
    kind: Literal["proportion"] = "proportion"
    a: RuleRef
    b: RuleRef
    ratio: float = Field(gt=0)
    tolerance: float = Field(ge=0)


class DerivedRule(_Rule):
    kind: Literal["derived"] = "derived"
    subject: RuleRef | None = None
    condition: str | None = None


AnyRule = Annotated[
    ForbiddenActionRule | StageInvariantRule | ProportionRule | DerivedRule,
    Field(discriminator="kind"),
]
RULES_ADAPTER: TypeAdapter[list[AnyRule]] = TypeAdapter(list[AnyRule])


def parse_rules(config: Mapping[str, Any] | None) -> list[AnyRule]:
    """Rules of a universe config; raises InvalidInput on a malformed or duplicated rule."""
    raw = (config or {}).get("rules", [])
    try:
        rules = RULES_ADAPTER.validate_python(raw)
    except ValidationError as exc:
        raise InvalidInput(
            "invalid lint rules", errors=exc.errors(include_url=False, include_context=False)
        ) from exc
    seen: set[str] = set()
    for rule in rules:
        if rule.id in seen:
            raise InvalidInput(f"rule id '{rule.id}' is used twice")
        seen.add(rule.id)
    return rules


def split_ref(ref: str) -> tuple[str, str]:
    kind, slug = ref.split(":", 1)
    return kind, slug


def rule_refs(rule: AnyRule) -> list[str]:
    match rule:
        case ForbiddenActionRule():
            return [rule.subject]
        case StageInvariantRule():
            return [rule.location]
        case ProportionRule():
            return [rule.a, rule.b]
        case DerivedRule():
            return [rule.subject] if rule.subject else []


# ---------------------------------------------------------------- count statements

_NUMBER_WORDS = {
    # English
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    # French
    "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "sept": 7, "huit": 8,
    "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15,
    "seize": 16, "vingt": 20,
}  # fmt: skip
_COUNT_STATEMENT = re.compile(
    r"\b(?:exactly|exactement)\s+(\d+|[a-zà-ÿ]+)\s+([a-zà-ÿ][a-zà-ÿ-]*)", re.IGNORECASE
)


class CountInvariant(BaseModel):
    """'There are exactly six dryers.' → count=6, nouns=('dryer', + aliases)."""

    model_config = ConfigDict(frozen=True)

    count: int
    nouns: tuple[str, ...]


def number_value(token: str) -> int | None:
    token = token.lower()
    if token.isdigit():
        return int(token)
    return _NUMBER_WORDS.get(token)


def singular(noun: str) -> str:
    noun = noun.lower()
    if noun.endswith(("ies",)):
        return noun[:-3] + "y"
    if noun.endswith(("s", "x")) and len(noun) > 3:
        return noun[:-1]
    return noun


def count_invariant(rule: StageInvariantRule) -> CountInvariant | None:
    m = _COUNT_STATEMENT.search(rule.statement)
    if not m:
        return None
    count = number_value(m.group(1))
    if count is None:
        return None
    nouns = [singular(m.group(2))] + [singular(a) for a in rule.aliases]
    return CountInvariant(count=count, nouns=tuple(dict.fromkeys(nouns)))


def count_violations(inv: CountInvariant, text: str) -> list[str]:
    """Passages that number one of the counted things beyond the invariant's count.

    Caught: "dryer 7", "sécheuse n°7", "dryer #7", "7th dryer", "seven dryers".
    """
    found: list[str] = []
    for noun in inv.nouns:
        n = re.escape(noun)
        plural = rf"{n}(?:s|x|es)?"
        patterns: Sequence[re.Pattern[str]] = (
            re.compile(rf"\b{plural}\s*(?:#|n°|no\.?|number|numéro)?\s*(\d+)\b", re.I),
            re.compile(rf"\b(\d+)\s*(?:st|nd|rd|th|e|ème|eme)\s+{plural}\b", re.I),
            re.compile(rf"\b(\d+|[a-zà-ÿ]+)\s+{plural}\b", re.I),
        )
        for pattern in patterns:
            for m in pattern.finditer(text):
                value = number_value(m.group(1))
                if value is not None and value > inv.count:
                    found.append(m.group(0))
    return list(dict.fromkeys(found))
