"""Prices of the paid back ends: config/pricing.yaml, dated (ST-12, ADR 0006).

A model is priced per unit (second, image, 1,000 characters) or per token. Its rates are
dated: on a given day the rate in force is a promotion if one applies, else the list (or
unconfirmed) rate. A `Quote` is an estimate from these rules; what the provider bills is
recorded separately (`ProviderBilling`, the ledger's `basis`).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from studio_core.config import load_yaml
from studio_core.errors import ConfigError, NotFound

PRICING_FILE = "pricing.yaml"
PriceUnit = Literal["second", "minute", "image", "1k_chars", "token"]
RateKind = Literal["list", "promotion", "unconfirmed"]
_MILLION = Decimal(1_000_000)
_CENT_TENTHS = Decimal("0.0001")


def usd4(value: Decimal) -> Decimal:
    """Rounded as the ledger stores it (numeric(10, 4))."""
    return value.quantize(_CENT_TENTHS, rounding=ROUND_HALF_UP)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)


class TokenPrices(_Frozen):
    input_usd_per_m: Decimal = Field(ge=0)
    input_image_usd_per_m: Decimal | None = Field(
        default=None, ge=0, description="The images sent, when they cost more than the words"
    )
    output_text_usd_per_m: Decimal = Field(ge=0)
    output_image_usd_per_m: Decimal = Field(ge=0)


class VideoRates(_Frozen):
    """A second of video that costs more or less with its resolution and with what is given to
    the model (HeyGen Video 1, ADR 0024). `usd` of the rate is `alone` at the usual resolution."""

    alone: dict[str, Decimal] = Field(
        min_length=1, description="From words, or from the first image; by resolution"
    )
    with_references: dict[str, Decimal] = Field(
        min_length=1, description="From references: the seconds of the videos sent count too"
    )
    free_images: int = Field(default=0, ge=0)
    image_usd: Decimal = Field(default=Decimal(0), ge=0, description="Each reference beyond them")

    @model_validator(mode="after")
    def _same_resolutions(self) -> VideoRates:
        if set(self.alone) != set(self.with_references):
            raise ValueError("alone and with_references name the same resolutions")
        return self


class Rate(_Frozen):
    kind: RateKind
    usd: Decimal | None = Field(default=None, ge=0, description="Per unit (not per token)")
    with_video_usd: Decimal | None = Field(
        default=None,
        ge=0,
        description="Per second sent and produced alike, once the request carries a video",
    )
    tokens: TokenPrices | None = None
    video: VideoRates | None = None
    valid_from: date | None = Field(default=None, alias="from")
    until: date | None = None
    source: str
    checked: date | None = None
    note: str = ""

    def applies(self, day: date) -> bool:
        return (self.valid_from is None or self.valid_from <= day) and (
            self.until is None or day <= self.until
        )


class SizeTokens(_Frozen):
    """The tokens of an image a model draws at any size, at a quality (GPT Image 2.6, ADR 0021):
    the long side holds `cells` of the quality, the short side its share, and each cell weighs
    more in a larger picture: cells x (base_px + pixels) / px_per_token."""

    cells: dict[str, int] = Field(min_length=1)
    base_px: int = Field(ge=0)
    px_per_token: int = Field(gt=0)
    usual: str = Field(description="The quality the price per image of the catalogue is given at")

    @model_validator(mode="after")
    def _usual_is_known(self) -> SizeTokens:
        if self.usual not in self.cells:
            raise ValueError(f"usual: {self.usual} is not one of the qualities")
        return self

    def tokens(self, width: int, height: int, quality: str) -> int:
        cells = self.cells.get(quality)
        if cells is None:
            raise ConfigError(f"{PRICING_FILE}: no token count for the quality {quality}")
        short = round(cells * min(width, height) / max(width, height))
        return -(-cells * short * (self.base_px + width * height) // self.px_per_token)


class TokenEstimate(_Frozen):
    """Expected token counts of a call, for the estimate (à calibrer against `usage`)."""

    output_image_tokens: dict[str, int] = Field(default_factory=dict)  # by resolution
    output_size_tokens: SizeTokens | None = None  # or by size and quality
    input_tokens_per_image: int = Field(ge=0)
    chars_per_token: int = Field(gt=0)
    output_text_tokens: int = Field(ge=0)
    thinking_tokens: dict[str, int] = Field(default_factory=dict)
    margin: Decimal = Field(default=Decimal(1), ge=1)

    @model_validator(mode="after")
    def _one_way_to_count(self) -> TokenEstimate:
        if bool(self.output_image_tokens) == (self.output_size_tokens is not None):
            raise ValueError("give either output_image_tokens or output_size_tokens")
        return self


class TokenUse(_Frozen):
    input_tokens: int = Field(ge=0)
    input_image_tokens: int = Field(default=0, ge=0)
    output_text_tokens: int = Field(ge=0)
    output_image_tokens: int = Field(ge=0)


class ModelPricing(_Frozen):
    unit: PriceUnit
    label: str | None = Field(
        default=None, description="Its name on screen, for a service that is not a model to pick"
    )
    endpoint: str | None = Field(default=None, description="fal endpoint id, for its pricing API")
    rates: list[Rate] = Field(min_length=1)
    estimate: TokenEstimate | None = None

    @model_validator(mode="after")
    def _consistent(self) -> ModelPricing:
        for rate in self.rates:
            if self.unit == "token" and rate.tokens is None:
                raise ValueError("a token-priced model needs `tokens` on every rate")
            if self.unit != "token" and rate.usd is None:
                raise ValueError(f"a model priced per {self.unit} needs `usd` on every rate")
            if (rate.with_video_usd is not None or rate.video) and self.unit != "second":
                raise ValueError("with_video_usd and video are for a model priced per second")
            if rate.video and rate.usd not in rate.video.alone.values():
                raise ValueError("usd is what a second costs alone at the usual resolution")
        if self.unit == "token" and self.estimate is None:
            raise ValueError("a token-priced model needs an `estimate` block")
        return self

    def rate_on(self, day: date) -> Rate | None:
        """The promotion in force that day, else the list or unconfirmed rate."""
        applying = [r for r in self.rates if r.applies(day)]
        promotions = [r for r in applying if r.kind == "promotion"]
        chosen = promotions or applying
        return chosen[0] if chosen else None


class QuoteLine(_Frozen):
    label: str
    quantity: Decimal
    unit: str
    usd_per_unit: Decimal
    usd: Decimal


class Quote(_Frozen):
    """An estimate from the price rules, with what it rests on."""

    backend_id: str
    usd: Decimal
    lines: list[QuoteLine]
    rate: Rate
    on: date
    margin: Decimal = Decimal(1)

    @property
    def confirmed(self) -> bool:
        return self.rate.kind != "unconfirmed"


def _today() -> date:
    return datetime.now(UTC).date()


_UNIT_LABEL = {
    "second": "s",
    "minute": "min",
    "image": "image",
    "1k_chars": "1 000 caractères",
}


def _line(unit: str, quantity: Decimal, per: Decimal) -> QuoteLine:
    return QuoteLine(
        label=_UNIT_LABEL[unit],
        quantity=quantity,
        unit=unit,
        usd_per_unit=per,
        usd=usd4(quantity * per),
    )


class PriceBook:
    def __init__(self, models: Mapping[str, ModelPricing]) -> None:
        self._models = dict(models)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], source: str = PRICING_FILE) -> PriceBook:
        unknown = set(data) - {"currency", "models"}
        if unknown:
            raise ConfigError(f"{source}: unknown top-level key(s) {', '.join(sorted(unknown))}")
        if data.get("currency", "USD") != "USD":
            raise ConfigError(f"{source}: only USD prices are supported")
        raw = data.get("models") or {}
        if not isinstance(raw, Mapping):
            raise ConfigError(f"{source}: 'models' must be a mapping")
        models: dict[str, ModelPricing] = {}
        for backend_id, entry in raw.items():
            try:
                models[backend_id] = ModelPricing.model_validate(entry)
            except ValidationError as exc:
                raise ConfigError(f"{source}: {backend_id}: {exc.errors()[0]['msg']}") from exc
        return cls(models)

    def __contains__(self, backend_id: object) -> bool:
        return backend_id in self._models

    def items(self) -> list[tuple[str, ModelPricing]]:
        return list(self._models.items())

    def get(self, backend_id: str) -> ModelPricing:
        try:
            return self._models[backend_id]
        except KeyError:
            raise NotFound(f"no price for '{backend_id}' in {PRICING_FILE}") from None

    def rate(self, backend_id: str, day: date | None = None) -> Rate:
        day = day or _today()
        rate = self.get(backend_id).rate_on(day)
        if rate is None:
            raise ConfigError(f"{PRICING_FILE}: {backend_id} has no rate on {day.isoformat()}")
        return rate

    # ------------------------------------------------------------- quotes
    def quote_units(
        self,
        backend_id: str,
        quantity: Decimal | int | float,
        day: date | None = None,
        *,
        with_video: bool = False,
    ) -> Quote:
        """Priced per second, minute, image or 1,000 characters (characters given as is).
        `with_video`: the seconds sent and produced of a request that carries a video, for a
        model with another rate then."""
        pricing = self.get(backend_id)
        if pricing.unit == "token":
            raise ConfigError(f"{backend_id} is priced per token: use quote_tokens")
        day = day or _today()
        rate = self.rate(backend_id, day)
        per = rate.with_video_usd if with_video else rate.usd
        if per is None:
            raise ConfigError(f"{PRICING_FILE}: {backend_id} has no rate for a video sent")
        units = Decimal(str(quantity))
        billed = units / 1000 if pricing.unit == "1k_chars" else units
        line = _line(pricing.unit, billed, per)
        return Quote(backend_id=backend_id, usd=line.usd, lines=[line], rate=rate, on=day)

    def quote_video(
        self,
        backend_id: str,
        seconds: Decimal | int | float,
        *,
        resolution: str,
        referenced: bool,
        images: int = 0,
        day: date | None = None,
    ) -> Quote:
        """A clip of a model whose price follows its resolution (`Rate.video`): `seconds` made
        and sent, and the reference images beyond the free ones."""
        day = day or _today()
        rate = self.rate(backend_id, day)
        if rate.video is None:
            raise ConfigError(f"{PRICING_FILE}: {backend_id} has no price by resolution")
        rates = rate.video.with_references if referenced else rate.video.alone
        if resolution not in rates:
            raise ConfigError(f"{PRICING_FILE}: {backend_id} has no price at {resolution}")
        lines = [_line("second", Decimal(str(seconds)), rates[resolution])]
        if referenced and (more := images - rate.video.free_images) > 0:
            lines.append(_line("image", Decimal(more), rate.video.image_usd))
        usd = usd4(sum((line.usd for line in lines), Decimal(0)))
        return Quote(backend_id=backend_id, usd=usd, lines=lines, rate=rate, on=day)

    def token_estimate(self, backend_id: str) -> TokenEstimate:
        estimate = self.get(backend_id).estimate
        if estimate is None:
            raise ConfigError(f"{backend_id} is not priced per token")
        return estimate

    def expected_tokens(
        self,
        backend_id: str,
        *,
        images_out: int,
        prompt_chars: int,
        images_in: int,
        resolution: str = "",
        thinking: str | None = None,
        size: tuple[int, int] | None = None,
        quality: str = "",
    ) -> TokenUse:
        """What a call should use, from the `estimate` block (à calibrer): by `resolution`, or
        by `size` and `quality` for a model that draws at any size."""
        est = self.token_estimate(backend_id)
        if est.output_size_tokens is not None:
            if size is None:
                raise ConfigError(f"{backend_id} is priced by the size of the image")
            per_image = est.output_size_tokens.tokens(*size, quality)
        elif resolution in est.output_image_tokens:
            per_image = est.output_image_tokens[resolution]
        else:
            raise ConfigError(f"{PRICING_FILE}: {backend_id} has no token count for {resolution}")
        prompt_tokens = -(-prompt_chars // est.chars_per_token)
        sent = images_in * est.input_tokens_per_image
        tokens = self.rate(backend_id).tokens
        apart = tokens is not None and tokens.input_image_usd_per_m is not None
        return TokenUse(
            input_tokens=prompt_tokens + (0 if apart else sent),
            input_image_tokens=sent if apart else 0,
            output_text_tokens=est.output_text_tokens + est.thinking_tokens.get(thinking or "", 0),
            output_image_tokens=images_out * per_image,
        )

    def quote_tokens(
        self,
        backend_id: str,
        use: TokenUse,
        day: date | None = None,
        *,
        with_margin: bool = True,
    ) -> Quote:
        day = day or _today()
        rate = self.rate(backend_id, day)
        assert rate.tokens is not None  # checked at load
        prices = rate.tokens
        lines = [
            QuoteLine(
                label=label,
                quantity=Decimal(count),
                unit="token",
                usd_per_unit=per_m / _MILLION,
                usd=Decimal(count) * per_m / _MILLION,
            )
            for label, count, per_m in (
                (
                    "tokens d'entrée (texte, images)"
                    if prices.input_image_usd_per_m is None
                    else "tokens d'entrée (texte)",
                    use.input_tokens,
                    prices.input_usd_per_m,
                ),
                (
                    "tokens des images envoyées",
                    use.input_image_tokens,
                    prices.input_image_usd_per_m or prices.input_usd_per_m,
                ),
                (
                    "tokens de texte et de réflexion",
                    use.output_text_tokens,
                    prices.output_text_usd_per_m,
                ),
                ("tokens d'image produits", use.output_image_tokens, prices.output_image_usd_per_m),
            )
            if count
        ]
        margin = self.token_estimate(backend_id).margin if with_margin else Decimal(1)
        usd = usd4(sum((line.usd for line in lines), Decimal(0)) * margin)
        return Quote(backend_id=backend_id, usd=usd, lines=lines, rate=rate, on=day, margin=margin)

    def per_unit_usd(self, backend_id: str, day: date | None = None) -> float:
        """The price per second, image or 1,000 characters on that day, as the capability
        registry shows it. A token-priced image model: one image at the smallest resolution, or
        a square of 1024 at its usual quality."""
        pricing = self.get(backend_id)
        if pricing.unit != "token":
            rate = self.rate(backend_id, day)
            assert rate.usd is not None
            return float(rate.usd)
        est = self.token_estimate(backend_id)
        by_size = est.output_size_tokens
        use = self.expected_tokens(
            backend_id,
            images_out=1,
            prompt_chars=400,
            images_in=0,
            resolution=min(est.output_image_tokens, key=est.output_image_tokens.__getitem__)
            if by_size is None
            else "",
            size=None if by_size is None else (1024, 1024),
            quality="" if by_size is None else by_size.usual,
        )
        return float(self.quote_tokens(backend_id, use, day).usd)


def load_prices(config_dir: Path) -> PriceBook:
    return PriceBook.from_mapping(
        load_yaml(PRICING_FILE, config_dir), source=str(config_dir / PRICING_FILE)
    )
